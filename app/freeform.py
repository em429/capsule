"""Highlights that aren't in Calibre: books it doesn't have, and other things to remember.
Also the notes added or edited in Capsule on Calibre's highlights (note_edits).

They live in their own SQLite file (FREEFORM_DB), which the server writes to and
deploy.sh never touches. Highlights are grouped into collections by (kind, title).
models.py reads them through its views, where a collection is a "book" whose id is
the collection id negated.
"""
import contextlib
import os
import sqlite3
import time
import uuid
from contextlib import closing

from flask import current_app

KINDS = {"book": "Book", "other": "Other item"}

SCHEMA = """
CREATE TABLE IF NOT EXISTS collections (
    id INTEGER PRIMARY KEY,
    kind TEXT NOT NULL CHECK (kind IN ('book', 'other')),
    title TEXT NOT NULL,
    UNIQUE (kind, title)
);
CREATE TABLE IF NOT EXISTS highlights (
    id TEXT PRIMARY KEY,
    collection_id INTEGER NOT NULL REFERENCES collections(id),
    text TEXT NOT NULL,
    notes TEXT,
    timestamp REAL NOT NULL,
    source TEXT  -- the article a highlight came from, when the collection is a category
);
CREATE TABLE IF NOT EXISTS note_edits (
    annot_id TEXT PRIMARY KEY,
    note TEXT NOT NULL,  -- '' means the note was removed
    base TEXT NOT NULL   -- Calibre's note when this one was saved, to tell if it changed since
);
"""


def _connect():
    path = current_app.config["FREEFORM_DB"]
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    conn.executescript(SCHEMA)
    # Files made before highlights had a source lack the column.
    if "source" not in [row["name"] for row in conn.execute("PRAGMA table_info(highlights)")]:
        with contextlib.suppress(sqlite3.OperationalError):  # another worker just added it
            conn.execute("ALTER TABLE highlights ADD COLUMN source TEXT")
    return conn


def _collection_id(conn, kind, title):
    conn.execute("INSERT OR IGNORE INTO collections (kind, title) VALUES (?, ?)", (kind, title))
    return conn.execute(
        "SELECT id FROM collections WHERE kind = ? AND title = ?", (kind, title)
    ).fetchone()["id"]


def add_highlight(kind, title, text, notes=None, timestamp=None, highlight_id=None, source=None):
    """Store a highlight and return its id. An id that already exists is left alone."""
    highlight_id = highlight_id or f"ff-{uuid.uuid4().hex}"
    with closing(_connect()) as conn, conn:
        conn.execute(
            "INSERT OR IGNORE INTO highlights (id, collection_id, text, notes, timestamp, source)"
            " VALUES (?, ?, ?, ?, ?, ?)",
            (highlight_id, _collection_id(conn, kind, title), text, notes or None,
             time.time() if timestamp is None else timestamp, source),
        )
    return highlight_id


def get_highlight(highlight_id):
    if not os.path.exists(current_app.config["FREEFORM_DB"]):
        return None
    with closing(_connect()) as conn:
        row = conn.execute(
            "SELECT h.id, h.text, h.notes, c.kind, c.title FROM highlights h"
            " JOIN collections c ON c.id = h.collection_id WHERE h.id = ?",
            (highlight_id,),
        ).fetchone()
    return dict(row) if row else None


def update_highlight(highlight_id, kind, title, text, notes=None):
    with closing(_connect()) as conn, conn:
        conn.execute(
            "UPDATE highlights SET collection_id = ?, text = ?, notes = ? WHERE id = ?",
            (_collection_id(conn, kind, title), text, notes or None, highlight_id),
        )
        _drop_empty_collections(conn)


def set_note(highlight_id, note):
    with closing(_connect()) as conn, conn:
        conn.execute("UPDATE highlights SET notes = ? WHERE id = ?", (note or None, highlight_id))


def save_note_edit(annot_id, note, calibre_note):
    """Keep `note` for a Calibre highlight whose note in Calibre is `calibre_note`.
    A note that says what Calibre's does needs no entry."""
    calibre_note = calibre_note or ""
    with closing(_connect()) as conn, conn:
        if note == calibre_note.strip():
            conn.execute("DELETE FROM note_edits WHERE annot_id = ?", (annot_id,))
        else:
            conn.execute(
                "INSERT OR REPLACE INTO note_edits (annot_id, note, base) VALUES (?, ?, ?)",
                (annot_id, note, calibre_note),
            )


def delete_highlight(highlight_id):
    with closing(_connect()) as conn, conn:
        conn.execute("DELETE FROM highlights WHERE id = ?", (highlight_id,))
        _drop_empty_collections(conn)


def _drop_empty_collections(conn):
    conn.execute("DELETE FROM collections WHERE id NOT IN (SELECT collection_id FROM highlights)")
