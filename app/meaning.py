"""Related highlights by meaning: the file tools/embed_related.py writes on the machine with
the library, and the app only reads. For each highlight it lists the closest ones from other
books. No app imports.
"""
import hashlib
import json
import struct

SCHEMA = """
CREATE TABLE highlights (
    n INTEGER PRIMARY KEY,
    id TEXT NOT NULL UNIQUE,
    text_hash TEXT NOT NULL,  -- of the text the list was worked out for
    nearest BLOB NOT NULL     -- the n of each, closest first
);
"""


def text_hash(text):
    return hashlib.sha256(text.encode()).hexdigest()[:16]


def pack(numbers):
    return struct.pack(f"<{len(numbers)}I", *numbers)


def nearest(conn, annotation_id, text):
    """Ids of the highlights closest in meaning, closest first, or None if the file doesn't
    cover this highlight as it reads now."""
    row = conn.execute("SELECT text_hash, nearest FROM highlights WHERE id = ?", (annotation_id,)).fetchone()
    if not row or row[0] != text_hash(text):
        return None
    numbers = [number for number, in struct.iter_unpack("<I", row[1])]
    ids = dict(conn.execute(
        "SELECT n, id FROM highlights WHERE n IN (SELECT value FROM json_each(?))", (json.dumps(numbers),)))
    return [ids[number] for number in numbers if number in ids]
