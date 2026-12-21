#!/usr/bin/env bash
set -euo pipefail

# Path to your Calibre library's metadata.db. Required, e.g.:
#   CALIBRE_DB="$HOME/Calibre Library/metadata.db" ./deploy.sh
SRC="${CALIBRE_DB:?Set CALIBRE_DB to the path of your Calibre metadata.db}"
[[ -f "$SRC" ]] || { echo "CALIBRE_DB is not a file: $SRC" >&2; exit 1; }

# Creates an empty file with a unique random name (something like /tmp/tmp.aB3xY9)
TMP="$(mktemp)"

# Registers a cleanup command that bash runs whenever the script exits, however it exits
trap 'rm -f "$TMP"' EXIT


# Consistent snapshot (safe even if Calibre is open)

## This uses SQLite's built-in backup command to write a copy of metadata.db into the temp file. The reason not to use a plain cp is that a database file can be mid-write when you copy it. If Calibre is saving something at that moment, cp can give you a half-updated file that's corrupted or inconsistent. .backup goes through SQLite itself, which reads the database in a consistent state and retries if someone writes during the copy, so you always get a valid snapshot as of one moment in time.
sqlite3 "$SRC" ".backup '$TMP'"

# SHA-256 of the snapshot. macOS has shasum rather than sha256sum; both print the same hash.
LOCAL_SHA="$(shasum -a 256 "$TMP" | cut -d' ' -f1)"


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

## The upload is skipped when the volume already has this exact file (same SHA-256). After the upload, the .new file's hash is checked against the snapshot before the swap, so a cut-off upload never replaces the live database.
sync_db() {
  local remote_sha remote_new
  remote_sha="$(fly ssh console -C "sha256sum /data/metadata.db" 2>/dev/null | grep -oE '^[0-9a-f]{64}' || true)"
  if [[ "$remote_sha" == "$LOCAL_SHA" ]]; then
    echo "metadata.db on the volume is unchanged; skipping upload"
    return 0
  fi

  fly ssh console -C "sh -c 'cat > /data/metadata.db.new'" < "$TMP"

  remote_new="$(fly ssh console -C "sha256sum /data/metadata.db.new" | grep -oE '^[0-9a-f]{64}' || true)"
  if [[ "$remote_new" != "$LOCAL_SHA" ]]; then
    echo "Upload check failed: /data/metadata.db.new does not match the snapshot. Live database not changed." >&2
    return 1
  fi
  fly ssh console -C "mv /data/metadata.db.new /data/metadata.db"
  echo "metadata.db uploaded and swapped in"
}


start_machines

# The DB sync runs in the background while fly deploy builds and ships the image. The
# build takes longer than the upload, so the sync normally finishes before the new
# machine replaces the old one. If it doesn't, the sync fails and the live database is
# untouched; re-run ./deploy.sh.
sync_db &
sync_pid=$!

deploy_status=0
fly deploy "$@" || deploy_status=$?

sync_status=0
wait "$sync_pid" || sync_status=$?

if (( sync_status != 0 )); then
  echo "DB sync failed (exit $sync_status). The app is still serving the previous metadata.db." >&2
fi
if (( deploy_status != 0 || sync_status != 0 )); then
  exit 1
fi
