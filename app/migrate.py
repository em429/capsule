"""One-time move of saved state from annotation row ids to Calibre's annot_id.

Old state files and digests are keyed by `annotations.id`. Calibre gives a book's
rows new ids whenever the viewer saves, so those keys detach from their highlights.
This rewrites them using the rows as they are now. A key that no longer has a row is
kept as "row:<id>", so nothing is lost and it is never matched against a later id.
"""
import os
import shutil
from contextlib import closing

from flask import current_app

from app.models import get_db_connection
from app.utils import file_version, load_digests, load_state, update_digests, update_state

# The versions of the state and digest files last found to hold no row ids.
_checked = None


def migrate_row_ids():
    """Cheap when there is nothing to do, so it can run before every request. The files
    are only read again once they change, as when an old backup is restored."""
    global _checked
    # Taken before reading, so a change made meanwhile is picked up next time.
    version = tuple(file_version(current_app.config[name]) for name in ("STATE_FILE", "DIGEST_FILE"))
    if version == _checked:
        return
    old_state = any(key.isdigit() for key in load_state())
    old_digests = any(isinstance(i, int) for ids in load_digests().values() for i in ids)
    if not (old_state or old_digests):
        _checked = version
        return
    if not os.path.exists(current_app.config["DB_PATH"]):
        return

    with closing(get_db_connection()) as conn:
        uuids = {row["id"]: row["annot_id"] for row in conn.execute("SELECT id, annot_id FROM main.annotations")}

    def move_state(state):
        for key in [key for key in state if key.isdigit()]:
            entry = state.pop(key)
            new_key = uuids.get(int(key), f"row:{key}")
            state[new_key] = _merge(state.get(new_key), entry)

    def move_digests(digests):
        for day, ids in digests.items():
            moved = [uuids.get(i) if isinstance(i, int) else i for i in ids]
            digests[day] = [i for i in moved if i]

    if old_state:
        backup = current_app.config["STATE_FILE"] + ".before-annot-id"
        if not os.path.exists(backup):
            shutil.copy2(current_app.config["STATE_FILE"], backup)
        update_state(move_state)
    if old_digests:
        update_digests(move_digests)


def _merge(first, second):
    """Combine two entries that turn out to be the same highlight. The one read most
    recently supplies the review fields; a favorite or archived flag on either stays."""
    if first is None:
        return second
    older, newer = sorted((first, second), key=lambda entry: entry.get("last_read") or 0)
    merged = {**older, **newer}
    for flag in ("favorite", "archived"):
        if older.get(flag) or newer.get(flag):
            merged[flag] = True
    return merged
