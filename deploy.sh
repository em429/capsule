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


# Upload to the volume, then atomically swap it in

## "Atomic" means an operation happens all at once or not at all, with no visible in-between state. A rename (mv) within the same filesystem is atomic: at any instant, metadata.db is either the complete old file or the complete new file, never something in between.

## With the swap, the app keeps reading the old, intact file during the whole upload. If the upload fails, only the .new file is incomplete, and the live database is untouched. Only when the full file has arrived does mv replace it in one step.
fly ssh console -C "sh -c 'cat > /data/metadata.db.new'" < "$TMP"
fly ssh console -C "mv /data/metadata.db.new /data/metadata.db"

fly deploy "$@"
