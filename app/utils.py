import contextlib
import fcntl
import json
import os
import re
import tempfile
import unicodedata
from datetime import datetime
from zoneinfo import ZoneInfo

from flask import current_app, has_request_context, request

from app.context import CONTEXT_CHARS, MORE_CHARS
from app.review import default_interval_days, next_interval_days


def to_datetime(value, format="%Y-%m-%d %H:%M:%S"):
    """`value`, in epoch seconds, on the clock of DIGEST_TIMEZONE. The server's own is UTC."""
    zone = ZoneInfo(current_app.config["DIGEST_TIMEZONE"])
    return datetime.fromtimestamp(value, zone).strftime(format)


def exact_time(value):
    """The date and time behind a relative one, shown on hover."""
    return to_datetime(value, "%Y-%m-%d %H:%M")


def time_ago(value, now=None):
    """How long ago the epoch time `value` was, such as "3 weeks ago"."""
    seconds = (datetime.now().timestamp() if now is None else now) - value
    if seconds < 60:
        return "just now"
    days = int(seconds // 86400)
    if days >= 365:
        number, unit = days // 365, "year"
    elif days >= 30:
        number, unit = min(days // 30, 11), "month"  # 360 days is not yet a year
    elif days >= 7:
        number, unit = days // 7, "week"
    elif days >= 1:
        number, unit = days, "day"
    elif seconds >= 3600:
        number, unit = int(seconds // 3600), "hour"
    else:
        number, unit = int(seconds // 60), "minute"
    return f"{number} {unit}{'' if number == 1 else 's'} ago"


# Letters that Unicode doesn't split into a plain letter and an accent. script.js has the same list.
_PLAIN_LETTERS = (("ł", "l"), ("ø", "o"), ("đ", "d"), ("æ", "ae"), ("œ", "oe"))
# The accents themselves, once NFKD has split them off. A regex, because search folds
# every highlight and looking at them one character at a time is several times slower.
_ACCENTS = re.compile("[\u0300-\u036f\u1ab0-\u1aff\u1dc0-\u1dff\u20d0-\u20ff\ufe20-\ufe2f]+")


def fold_text(text):
    """text without case or accents, so that "Orkeny" and "örkény" both find "Örkény"."""
    text = (text or "").casefold()
    if text.isascii():
        return text
    text = _ACCENTS.sub("", unicodedata.normalize("NFKD", text))
    for letter, plain in _PLAIN_LETTERS:
        text = text.replace(letter, plain)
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


def file_version(path):
    """Changes whenever the file does, without reading it."""
    try:
        stat = os.stat(path)
    except FileNotFoundError:
        return (path, None)
    return (path, stat.st_ino, stat.st_mtime_ns, stat.st_size)


def _load(setting):
    """A JSON file, read once per request. _locked_update drops what it rewrites, and
    outside a request (the push thread) every call reads."""
    path = current_app.config[setting]
    if not has_request_context():
        return _read_json(path)
    # On the request, not flask.g: g lasts as long as the app context, which can span requests.
    files = request.environ.setdefault("capsule.json_files", {})
    if path not in files:
        files[path] = _read_json(path)
    return files[path]


def load_state():
    """The whole state file. Don't change what this returns; use update_state."""
    return _load("STATE_FILE")


def load_digests():
    return _load("DIGEST_FILE")


def load_push():
    return _load("PUSH_FILE")


def load_login_failures():
    return _read_json(current_app.config["LOGIN_FAILURES_FILE"])


# What the settings page can change. Numbers: name -> (default, lowest, highest).
NUMBER_SETTINGS = {
    "context_chars": (CONTEXT_CHARS, 100, 5000),    # Text first shown on each side of a highlight.
    "context_more_chars": (MORE_CHARS, 100, 5000),  # Added by "show earlier" or "show later".
    "front_page_count": (3, 1, 20),                 # Random highlights on the front page.
    "related_count": (3, 0, 10),                    # Under focused view; 0 turns them off.
    "review_session_size": (10, 1, 50),
    "digest_count": (3, 1, 10),
}
# One of a few words: name -> the choices, the default first.
CHOICE_SETTINGS = {
    "theme": ("auto", "light", "dark"),             # "auto" follows the device.
    "text_size": ("normal", "small", "large", "larger"),
}
# And "push_time", HH:MM, which starts at PUSH_TIME from config.
TEXT_SETTINGS = {
    "calibre_folder": "books",  # The library's folder, which "open in Calibre" links name.
}
MAX_TEXT_SETTING = 100
SETTINGS = (*NUMBER_SETTINGS, *CHOICE_SETTINGS, *TEXT_SETTINGS, "push_time")


def parse_setting(name, text):
    """The value to store for what was typed, or None if the setting can't be that."""
    if name in NUMBER_SETTINGS:
        _, lowest, highest = NUMBER_SETTINGS[name]
        try:
            number = int(text)
        except ValueError:
            return None
        return number if lowest <= number <= highest else None
    if name in CHOICE_SETTINGS:
        return text if text in CHOICE_SETTINGS[name] else None
    if name in TEXT_SETTINGS:  # a folder's name, not a path
        text = text.strip()
        return text if 0 < len(text) <= MAX_TEXT_SETTING and not set("/\\") & set(text) else None
    return text if re.fullmatch(r"([01]\d|2[0-3]):[0-5]\d", text) else None


def read_setting(name):
    """The saved value, or the default if there is none or it isn't one the page would take."""
    if name in NUMBER_SETTINGS:
        default = NUMBER_SETTINGS[name][0]
    elif name in CHOICE_SETTINGS:
        default = CHOICE_SETTINGS[name][0]
    elif name in TEXT_SETTINGS:
        default = TEXT_SETTINGS[name]
    else:
        default = current_app.config["PUSH_TIME"]
    value = _load("SETTINGS_FILE").get(name)
    # A number must have been stored as one, and the rest as text.
    wanted = int if name in NUMBER_SETTINGS else str
    if type(value) is not wanted or parse_setting(name, str(value)) is None:
        return default
    return value


def save_settings(values):
    _locked_update(current_app.config["SETTINGS_FILE"], lambda settings: settings.update(values))


def read_flags(state, annotation_id):
    """(is_favorite, last_read) for one annotation, from a state dict already loaded."""
    entry = state.get(str(annotation_id), {})
    last_read = entry.get("last_read")
    return bool(entry.get("favorite", False)), (float(last_read) if last_read else None)


def read_archived(state, annotation_id):
    return bool(state.get(str(annotation_id), {}).get("archived", False))


def archived_ids_json(state):
    """Archived annotation ids as a JSON array, the parameter for models.db.NOT_ARCHIVED."""
    return json.dumps([key for key, entry in state.items() if entry.get("archived")])


# Highlights with this tag are words to look up. Nothing resurfaces them or counts them with
# the rest; the places that list what was asked for still do.
VOCABULARY_TAG = "vocabulary"


def is_vocabulary(tags):
    return any(fold_text(tag) == VOCABULARY_TAG for tag in tags)


def read_vocabulary(state, annotation_id):
    return is_vocabulary(read_tags(state, annotation_id))


def vocabulary_ids(state):
    return [key for key in state if read_vocabulary(state, key)]


def not_resurfaced_ids_json(state):
    """Archived and vocabulary ids, the parameter for models.db.NOT_ARCHIVED in queries that
    resurface highlights or count them on the stats page."""
    archived = json.loads(archived_ids_json(state))
    return json.dumps(sorted({*archived, *vocabulary_ids(state)}))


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
    if has_request_context():
        request.environ.get("capsule.json_files", {}).pop(path, None)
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


def update_login_failures(change):
    """Locked read-modify-write of the failed logins. See _locked_update."""
    return _locked_update(current_app.config["LOGIN_FAILURES_FILE"], change)


def is_favorite(annotation_id):
    return read_flags(load_state(), annotation_id)[0]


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


def save_place(annotation_id):
    """Remember that focused view stepped to this highlight, so its book can resume here."""

    def change(state):
        entry = state.setdefault(str(annotation_id), {"favorite": False, "last_read": None})
        entry["place"] = datetime.now().timestamp()

    update_state(change)


def forget_state(annotation_ids):
    """Drop everything stored about highlights that have been deleted for good."""

    def change(state):
        for annotation_id in annotation_ids:
            state.pop(str(annotation_id), None)

    update_state(change)


MAX_TAG_LENGTH = 50


def clean_tags(text):
    """The tag names in a comma-separated string, without blanks, extra spaces or repeats."""
    names = {}
    for part in text.split(","):
        name = " ".join(part.split())
        if name:
            names.setdefault(fold_text(name), name)
    return list(names.values())


def read_tags(state, annotation_id):
    return list(state.get(str(annotation_id), {}).get("tags", []))


def all_tags(state):
    """Every tag in use, in alphabetical order."""
    names = {fold_text(name): name for entry in state.values() for name in entry.get("tags", [])}
    return [names[key] for key in sorted(names)]


def add_tags(annotation_id, names):
    """Put these tags on the highlight and return all it now has. Tags that differ only
    in case or accents are one tag, spelled as it was first written."""

    def change(state):
        spelling = {fold_text(name): name for name in all_tags(state)}
        entry = state.setdefault(str(annotation_id), {"favorite": False, "last_read": None})
        tags = entry.setdefault("tags", [])
        for name in names:
            name = spelling.get(fold_text(name), name)
            if name not in tags:
                tags.append(name)
        return list(tags)

    return update_state(change)


def set_tags(annotation_id, names):
    """Make these the highlight's tags, taking off any others, and return them. Spelling
    follows add_tags."""

    def change(state):
        spelling = {fold_text(name): name for name in all_tags(state)}
        entry = state.get(str(annotation_id))
        if entry is None:
            if not names:
                return []
            entry = state.setdefault(str(annotation_id), {"favorite": False, "last_read": None})
        entry["tags"] = list(dict.fromkeys(spelling.get(fold_text(name), name) for name in names))
        return list(entry["tags"])

    return update_state(change)


def remove_tag(annotation_id, name):
    """Take the tag off the highlight and return the ones left."""

    def change(state):
        entry = state.get(str(annotation_id), {})
        tags = [tag for tag in entry.get("tags", []) if fold_text(tag) != fold_text(name)]
        if "tags" in entry:
            entry["tags"] = tags
        return tags

    return update_state(change)


def find_tag(state, name):
    """The tag in use that `name` means, as it is written, or None."""
    return next((tag for tag in all_tags(state) if fold_text(tag) == fold_text(name)), None)


def rename_tag(old, new):
    """Rename a tag on every highlight that has it, and return the name it now has.
    Onto another tag it merges the two, keeping that one's spelling."""

    def change(state):
        spelling = new
        if fold_text(new) != fold_text(old):
            spelling = find_tag(state, new) or new
        for entry in state.values():
            tags = entry.get("tags", [])
            if any(fold_text(tag) == fold_text(old) for tag in tags):
                renamed = [spelling if fold_text(tag) in (fold_text(old), fold_text(spelling)) else tag
                           for tag in tags]
                entry["tags"] = list(dict.fromkeys(renamed))
        return spelling

    return update_state(change)


def delete_tag(name):
    """Take the tag off every highlight."""

    def change(state):
        for entry in state.values():
            if "tags" in entry:
                entry["tags"] = [tag for tag in entry["tags"] if fold_text(tag) != fold_text(name)]

    update_state(change)


# What a mark changes, saved so that it can be undone.
_MARK_FIELDS = ("last_read", "read_count", "interval_days")


def update_last_read(annotation_id):
    """Mark the annotation as read now and return the epoch timestamp."""

    def change(state):
        entry = state.setdefault(str(annotation_id), {"favorite": False, "last_read": None})
        now = datetime.now().timestamp()
        previous_interval = read_interval(state, annotation_id)
        last_read = entry.get("last_read")
        entry["previous"] = {key: entry[key] for key in _MARK_FIELDS if key in entry}
        # Every read time, for a reading history. Entries read before the log existed
        # start it with the one time they still know.
        entry.setdefault("history", [last_read] if last_read else []).append(now)
        entry["interval_days"] = next_interval_days(previous_interval, last_read, now)
        entry["read_count"] = read_count(state, annotation_id) + 1
        entry["last_read"] = now
        return now

    return update_state(change)


def undo_last_read(annotation_id, marked_at):
    """Take back the mark made at `marked_at`, if it is still the latest one.

    Returns (undone, last_read), where last_read is the time now in effect or None.
    Only one mark can be taken back: the one before it is no longer remembered.
    """

    def change(state):
        entry = state.get(str(annotation_id), {})
        if "previous" not in entry or entry.get("last_read") != marked_at:
            return False, None
        previous = entry.pop("previous")
        for key in _MARK_FIELDS:
            if key in previous:
                entry[key] = previous[key]
            else:
                entry.pop(key, None)
        if entry.get("history", [])[-1:] == [marked_at]:
            entry["history"].pop()
        return True, entry.get("last_read")

    return update_state(change)


def generate_calibre_url(book_id, format, spine_index, start_cfi):
    # Calibre knows a library by its folder's name with "_" for spaces, and takes
    # anything beyond these characters in hex.
    library = read_setting("calibre_folder").replace(" ", "_")
    if not re.fullmatch(r"[A-Za-z0-9_-]+", library):
        library = f"_hex_-{library.encode().hex()}"
    return f"calibre://view-book/{library}/{book_id}/{format}?open_at=epubcfi(/{(spine_index + 1) * 2}{start_cfi})"


# Calibre stores chapter title as a json array, this function joins it into a string
def chapter_array_to_str(array):
    return " ".join(json.loads(array) if array else [])


def split_matches(text, term):
    """Cut `text` into (piece, is_match) pairs, so search results can mark `term`.
    Matches as the search does (see fold_text) and cuts the text as it is written."""
    needle = fold_text(term)
    if not needle:
        return [(text, False)]
    # Folding can change the length ("ß" becomes "ss"), so note which character of
    # `text` each folded one came from.
    folded, source = [], []
    for index, char in enumerate(text):
        for plain in fold_text(char):
            folded.append(plain)
            source.append(index)
    folded = "".join(folded)

    pieces, done = [], 0
    at = folded.find(needle)
    while at != -1:
        after = at + len(needle)
        # Up to the next character that survives folding, so a separate accent stays with its letter.
        end = max(source[after] if after < len(folded) else len(text), source[after - 1] + 1)
        start = max(source[at], done)
        if start < end:  # Two matches can fall inside one character, such as "s" in "ß".
            if done < start:
                pieces.append((text[done:start], False))
            pieces.append((text[start:end], True))
            done = end
        at = folded.find(needle, after)
    if done < len(text):
        pieces.append((text[done:], False))
    return pieces
