import contextlib
import fcntl
import functools
import json
import os
import re
import tempfile
import unicodedata
from datetime import datetime
from zoneinfo import ZoneInfo

from flask import current_app

from app.review import default_interval_days, next_interval_days


def to_datetime(value, format="%Y-%m-%d %H:%M:%S"):
    return datetime.fromtimestamp(value).strftime(format)


# Accents on Latin, Greek and Cyrillic letters. Marks outside this block can change which
# letter it is (the Japanese voicing mark, for one), so they are kept.
_ACCENTS = re.compile("[\u0300-\u036f]+")


@functools.cache
def _fold_char(char):
    return _ACCENTS.sub("", unicodedata.normalize("NFKD", char).casefold())


def fold(text):
    """A form of `text` for matching that ignores case and accents: "Örkény" -> "orkeny"."""
    text = (text or "").casefold()
    if text.isascii():
        return text
    # Search runs this on every highlight. A text has few distinct non-ASCII
    # characters, so replacing each is far faster than decomposing the whole text.
    for char in set(text):
        folded = _fold_char(char)
        if folded != char:
            text = text.replace(char, folded)
    return text


def digest_today():
    """Today's date as YYYY-MM-DD in the digest time zone."""
    zone = ZoneInfo(current_app.config["DIGEST_TIMEZONE"])
    return datetime.now(zone).date().isoformat()


def _read_json(path):
    try:
        with open(path) as f:
            return json.load(f)
    except FileNotFoundError:
        return {}


def load_state():
    """Read the whole state file. Callers that need many entries should call this once."""
    return _read_json(current_app.config["STATE_FILE"])


def load_digests():
    return _read_json(current_app.config["DIGEST_FILE"])


def load_push():
    return _read_json(current_app.config["PUSH_FILE"])


def read_flags(state, annotation_id):
    """(is_favorite, last_read) for one annotation, from a state dict already loaded."""
    entry = state.get(str(annotation_id), {})
    last_read = entry.get("last_read")
    return bool(entry.get("favorite", False)), (float(last_read) if last_read else None)


def read_archived(state, annotation_id):
    return bool(state.get(str(annotation_id), {}).get("archived", False))


def archived_ids_json(state):
    """Archived annotation ids as a JSON array, the parameter for models.NOT_ARCHIVED."""
    return json.dumps([key for key, entry in state.items() if entry.get("archived")])


def read_count(state, annotation_id):
    """How many times the annotation has been marked read. Entries written before
    this counter existed count as one mark if they have a last_read."""
    entry = state.get(str(annotation_id), {})
    if "read_count" in entry:
        return int(entry["read_count"])
    return 1 if entry.get("last_read") else 0


def read_interval(state, annotation_id):
    """Current interval in days for an annotation. Entries without a stored interval
    get one derived from their read count."""
    entry = state.get(str(annotation_id), {})
    if "interval_days" in entry:
        return int(entry["interval_days"])
    return default_interval_days(read_count(state, annotation_id))


def _write_state(path, state):
    # Write a temp file next to the target and rename it over the old file. A rename
    # is atomic, so a reader sees either the old file or the new one, never a mix.
    directory = os.path.dirname(os.path.abspath(path))
    fd, tmp_path = tempfile.mkstemp(dir=directory, prefix=".state-", suffix=".tmp")
    try:
        with os.fdopen(fd, "w") as f:
            json.dump(state, f)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp_path, path)
    except BaseException:
        with contextlib.suppress(FileNotFoundError):
            os.unlink(tmp_path)
        raise


def _locked_update(path, change):
    """Read, change and rewrite a JSON file while holding an exclusive lock.

    `change(data)` edits the dict in place and returns a value, which is returned
    here. Without the lock, two overlapping requests can each load the old file and
    the second write silently drops the first change.
    """
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    with open(path + ".lock", "a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        data = _read_json(path)
        result = change(data)
        _write_state(path, data)
    return result


def update_state(change):
    """Locked read-modify-write of the state file. See _locked_update."""
    return _locked_update(current_app.config["STATE_FILE"], change)


def update_digests(change):
    """Locked read-modify-write of the digest file. See _locked_update."""
    return _locked_update(current_app.config["DIGEST_FILE"], change)


def update_push(change):
    """Locked read-modify-write of the push file. See _locked_update."""
    return _locked_update(current_app.config["PUSH_FILE"], change)


def is_favorite(annotation_id):
    return read_flags(load_state(), annotation_id)[0]


def get_last_read(annotation_id):
    return read_flags(load_state(), annotation_id)[1]


def toggle_favorite(annotation_id):
    """Flip the favorite flag and return the new value."""

    def change(state):
        entry = state.setdefault(str(annotation_id), {"favorite": False, "last_read": None})
        entry["favorite"] = not entry.get("favorite", False)
        return entry["favorite"]

    return update_state(change)


def toggle_archived(annotation_id):
    """Flip the archived flag and return the new value."""

    def change(state):
        entry = state.setdefault(str(annotation_id), {"favorite": False, "last_read": None})
        entry["archived"] = not entry.get("archived", False)
        return entry["archived"]

    return update_state(change)


def update_last_read(annotation_id):
    """Mark the annotation as read now and return the epoch timestamp."""

    def change(state):
        entry = state.setdefault(str(annotation_id), {"favorite": False, "last_read": None})
        now = datetime.now().timestamp()
        previous_interval = read_interval(state, annotation_id)
        entry["interval_days"] = next_interval_days(previous_interval, entry.get("last_read"), now)
        entry["read_count"] = read_count(state, annotation_id) + 1
        entry["last_read"] = now
        return now

    return update_state(change)


def generate_calibre_url(book_id, spine_index, start_cfi):
    return f"calibre://view-book/books/{book_id}/EPUB?open_at=epubcfi(/{(spine_index + 1) * 2}{start_cfi})"


# Calibre stores chapter title as a json array, this function joins it into a string
def chapter_array_to_str(array):
    return " ".join(json.loads(array) if array else [])
