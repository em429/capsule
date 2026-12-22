"""Delete from the Calibre library the highlights deleted for good in Capsule.

    python3 -m tools.delete_from_calibre --library "/path/to/Calibre Library"

deploy.sh runs this after the backup and before it copies metadata.db. It reads which
highlights from the newest backup of freeform.db, backs up metadata.db, and deletes
them with Calibre's API. Once they are gone, later runs do nothing.
"""
import argparse
import json
import os
import shutil
import sqlite3
import subprocess
import sys
import tempfile
from contextlib import closing
from datetime import datetime
from pathlib import Path

from tools.import_readwise import CALIBRE_DEBUG, _calibre_is_running, _open_read_only, library_db

ROOT = Path(__file__).resolve().parent.parent
KEEP = 10  # copies of metadata.db


def purged_ids(freeform):
    with _open_read_only(Path(freeform)) as conn:
        if not conn.execute("SELECT 1 FROM sqlite_master WHERE name = 'calibre_trash'").fetchone():
            return []
        return [row[0] for row in conn.execute("SELECT annot_id FROM calibre_trash WHERE purged")]


def still_there(database, annot_ids):
    """The ids among these that the library hasn't deleted yet."""
    with _open_read_only(database) as conn:
        return [row[0] for row in conn.execute(
            "SELECT DISTINCT annot_id FROM annotations"
            " WHERE annot_id IN (SELECT value FROM json_each(?))"
            " AND NOT coalesce(json_extract(annot_data, '$.removed'), 0)",
            (json.dumps(annot_ids),))]


def back_up(database, dest):
    os.makedirs(dest, exist_ok=True)
    copy = dest / f"metadata.before-delete-{datetime.now():%Y%m%d-%H%M%S-%f}.db"
    with _open_read_only(database) as source, closing(sqlite3.connect(copy)) as target:
        source.backup(target)
    for old in sorted(dest.glob("metadata.before-delete-*.db"))[:-KEEP]:
        old.unlink()
    return copy


def main(argv=None):
    parser = argparse.ArgumentParser(description="Delete highlights purged in Capsule from Calibre.")
    parser.add_argument("--library", required=True, help="the Calibre library, or its metadata.db")
    parser.add_argument("--freeform", type=Path,
                        help="a copy of freeform.db (default: the newest in data/backups)")
    parser.add_argument("--backups", type=Path, default=ROOT / "data" / "backups",
                        help="where metadata.db is copied first")
    parser.add_argument("--calibre-debug", default=shutil.which("calibre-debug") or CALIBRE_DEBUG)
    args = parser.parse_args(argv)

    copies = sorted((ROOT / "data" / "backups").glob("freeform-*.db"))
    freeform = args.freeform or (copies[-1] if copies else None)
    ids = purged_ids(freeform) if freeform and freeform.exists() else []
    if not ids:
        return 0
    database = Path(library_db(args.library)).resolve()
    ids = still_there(database, ids)
    if not ids:
        return 0
    if _calibre_is_running():
        print(f"Calibre is running, so {len(ids)} deleted highlights stay in it for now. "
              "Close it and its viewer, then deploy again.", file=sys.stderr)
        return 1
    print(f"Backed up metadata.db to {back_up(database, args.backups.resolve())}")
    with tempfile.TemporaryDirectory() as tmp:
        plan = Path(tmp) / "plan.json"
        plan.write_text(json.dumps({"library": str(database.parent), "annot_ids": ids}))
        try:
            subprocess.run([args.calibre_debug, "-e", str(ROOT / "tools" / "calibre_delete.py"), "--", str(plan)],
                           check=True, stdin=subprocess.DEVNULL)
        except (OSError, subprocess.CalledProcessError) as error:
            print(f"Could not delete from Calibre: {error}", file=sys.stderr)
            return 1
    left = still_there(database, ids)
    print(f"Deleted {len(ids) - len(left)} highlights from the Calibre library")
    return 1 if left else 0


if __name__ == "__main__":
    sys.exit(main())
