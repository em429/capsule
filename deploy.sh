#!/usr/bin/env bash
set -euo pipefail

# Path to your Calibre library's metadata.db. Set it once:
#   git config capsule.calibredb "$HOME/Calibre Library/metadata.db"
# CALIBRE_DB overrides it for one run:
#   CALIBRE_DB="/another/metadata.db" ./deploy.sh
# The book text for the context view and the related highlights are worked out from the
# same library first and uploaded next to it.
#
#   ./deploy.sh --data-only    sync the library and what's built from it; leave the app as it is
# Other arguments go to fly deploy, both to the build and to the release.
data_only=0
if [[ "${1:-}" == "--data-only" ]]; then
  data_only=1
  shift
fi
ROOT="$(cd "$(dirname "$0")" && pwd)"
SRC="${CALIBRE_DB:-$(git -C "$ROOT" config --path capsule.calibredb || true)}"
[[ -n "$SRC" ]] || { echo "No Calibre library set. Run: git config capsule.calibredb \"/path/to/metadata.db\"" >&2; exit 1; }
[[ -f "$SRC" ]] || { echo "Calibre library is not a file: $SRC" >&2; exit 1; }
PYTHON="$ROOT/venv/bin/python"
[[ -x "$PYTHON" ]] || PYTHON=python3
LIBRARY="$(cd "$(dirname "$SRC")" && pwd)"

# Creates an empty file with a unique random name (something like /tmp/tmp.aB3xY9)
TMP="$(mktemp)"

BUILD_LOG="$(mktemp)"
build_pid=""

# Registers a cleanup command that bash runs whenever the script exits, however it exits.
# A build still running then is stopped: nothing will release it.
cleanup() {
  if [[ -n "$build_pid" ]]; then
    kill "$build_pid" 2>/dev/null || true
    wait "$build_pid" 2>/dev/null || true
  fi
  rm -f "$TMP" "$BUILD_LOG"
}
trap cleanup EXIT

# The image is built while the backup and the data sync run, and released after them.
# Its output goes to a file, so it doesn't get mixed up with theirs.
if (( ! data_only )); then
  app="$(sed -nE "s/^app *= *['\"]([^'\"]+).*/\1/p" "$ROOT/fly.toml")"
  [[ -n "$app" ]] || { echo "No app name in fly.toml." >&2; exit 1; }
  label="deployment-$(date +%Y%m%d%H%M%S)-$$"
  echo "Building the image in the background."
  # exec, so that the process to stop is fly itself.
  (exec fly deploy --build-only --push --image-label "$label" "$@") </dev/null >"$BUILD_LOG" 2>&1 &
  build_pid=$!
fi


# Machine: the app auto-stops when idle, and fly ssh console fails while it is stopped.
# Start any stopped machine before talking to the volume. (Assumes fly machine start
# waits until the machine is running.)
start_machines() {
  local ids
  ids="$(fly machine list --json | python3 -c '
import json, sys
for m in json.load(sys.stdin):
    if m["state"] != "started":
        print(m["id"])
')"
  for id in $ids; do
    fly machine start "$id"
  done
}


# Upload to the volume, then atomically swap it in

## "Atomic" means an operation happens all at once or not at all, with no visible in-between state. A rename (mv) within the same filesystem is atomic: at any instant, metadata.db is either the complete old file or the complete new file, never something in between.

## With the swap, the app keeps reading the old, intact file during the whole upload. If the upload fails, only the .new file is incomplete, and the live database is untouched. Only when the full file has arrived does mv replace it in one step.

## The upload is skipped when the volume already has this exact file (same SHA-256). After the upload, the .new file's hash is checked against the local one before the swap, so a cut-off upload never replaces the live file.
sync_file() {
  local file="$1" name="$2" compress="${3:-}" local_sha remote_sha remote_new
  # SHA-256. macOS has shasum rather than sha256sum; both print the same hash.
  local_sha="$(shasum -a 256 "$file" | cut -d' ' -f1)"
  remote_sha="$(grep -E "^[0-9a-f]{64} +/data/${name}[[:space:]]*$" <<<"$REMOTE_SHAS" | cut -d' ' -f1 || true)"
  if [[ "$remote_sha" == "$local_sha" ]]; then
    echo "$name on the volume is unchanged; skipping upload"
    return 0
  fi

  if [[ -n "$compress" ]]; then
    gzip -c "$file" | fly ssh console -C "sh -c 'gunzip > /data/$name.new'"
  else
    fly ssh console -C "sh -c 'cat > /data/$name.new'" < "$file"
  fi

  remote_new="$(fly ssh console -C "sha256sum /data/$name.new" | grep -oE '^[0-9a-f]{64}' || true)"
  if [[ "$remote_new" != "$local_sha" ]]; then
    echo "Upload check failed: /data/$name.new does not match the local file. Live $name not changed." >&2
    return 1
  fi
  fly ssh console -C "mv /data/$name.new /data/$name"
  echo "$name uploaded and swapped in"
}

# set -e doesn't apply inside a function called from a list, so each step is checked.
sync_data() {
  # All the hashes in one call, since each call takes about 2 s to connect. sha256sum fails
  # when a file is missing but still prints the others', and a file with no hash is uploaded.
  REMOTE_SHAS="$(fly ssh console -C "sha256sum /data/metadata.db /data/context.db /data/related.db" 2>/dev/null || true)"
  # The library compresses to less than half; the book text hardly at all.
  sync_file "$TMP" metadata.db compress || return 1
  if [[ -f "$CONTEXT_FILE" ]]; then
    sync_file "$CONTEXT_FILE" context.db || return 1
  fi
  if [[ -f "$RELATED_FILE" ]]; then
    sync_file "$RELATED_FILE" related.db || return 1
  fi
}


start_machines

# Favorites, read history and freeform highlights exist only on the volume, so copy them
# here before anything changes. A failure is reported but doesn't stop the deploy, which
# doesn't write to either file.
backup_status=0
(cd "$ROOT" && "$PYTHON" -m tools.backup) || backup_status=$?

# Highlights deleted for good in the app are now deleted from the library, so this comes
# before the copy. The backup just made says which. On failure they stay hidden in the app.
delete_status=0
(cd "$ROOT" && "$PYTHON" -m tools.delete_from_calibre --library "$LIBRARY/$(basename "$SRC")") || delete_status=$?

# Consistent snapshot (safe even if Calibre is open)

## This uses SQLite's built-in backup command to write a copy of metadata.db into the temp file. The reason not to use a plain cp is that a database file can be mid-write when you copy it. If Calibre is saving something at that moment, cp can give you a half-updated file that's corrupted or inconsistent. .backup goes through SQLite itself, which reads the database in a consistent state and retries if someone writes during the copy, so you always get a valid snapshot as of one moment in time.
sqlite3 "$SRC" ".backup '$TMP'"

# Text of the highlighted books, for the context view. Only changed books are extracted
# again, and a run with nothing new leaves the file as it was. A failure here doesn't
# stop the deploy: whatever text is already extracted is still uploaded.
CONTEXT_FILE="${CONTEXT_DB:-$ROOT/data/context.db}"
case "$CONTEXT_FILE" in /*) ;; *) CONTEXT_FILE="$PWD/$CONTEXT_FILE" ;; esac
(cd "$ROOT" && "$PYTHON" -m tools.extract_context --library "$LIBRARY" --out "$CONTEXT_FILE") \
  || echo "Warning: could not extract book text; continuing without new context." >&2

# Each highlight's closest others by meaning, for the related highlights. Only new or
# edited ones are worked through again, and a run with nothing new leaves the file as it
# was. A failure here doesn't stop the deploy: the app falls back to shared words for
# what the file doesn't cover.
RELATED_FILE="${RELATED_DB:-$ROOT/data/related.db}"
case "$RELATED_FILE" in /*) ;; *) RELATED_FILE="$PWD/$RELATED_FILE" ;; esac
(cd "$ROOT" && "$PYTHON" -m tools.embed_related --db "$TMP" --out "$RELATED_FILE") \
  || echo "Warning: could not update the related highlights; continuing with the old ones." >&2

# Data first, then the release, never both at once: it replaces the machine, which cuts
# off an upload that is still running. The app is released even if the sync fails.
sync_status=0
sync_data || sync_status=$?

deploy_status=0
if (( ! data_only )); then
  echo "Waiting for the image build."
  build_status=0
  wait "$build_pid" || build_status=$?
  build_pid=""
  cat "$BUILD_LOG"
  if (( build_status == 0 )); then
    fly deploy --image "registry.fly.io/$app:$label" "$@" || deploy_status=$?
  else
    echo "The image build failed (see above), so the app was not deployed." >&2
    deploy_status=$build_status
  fi
fi

if (( backup_status != 0 )); then
  echo "Warning: backup failed (see above). Run it again with: python3 -m tools.backup" >&2
fi
if (( delete_status != 0 )); then
  echo "Warning: deleted highlights are still in Calibre (see above). The next deploy tries again." >&2
fi
if (( sync_status != 0 )); then
  echo "Data sync failed (exit $sync_status). A file that failed to upload is still the previous one on the server." >&2
fi
if (( deploy_status != 0 || sync_status != 0 )); then
  exit 1
fi
