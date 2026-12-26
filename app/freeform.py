"""Highlights that aren't in Calibre: books it doesn't have, and other things to remember.
Also the notes added or edited in Capsule on Calibre's highlights (note_edits).
Deleting a highlight only marks it: it sits in the trash until removed for good. A freeform one
gets deleted_at. A Calibre one gets a calibre_trash row, since the app never writes the library;
once purged it stays hidden, and tools/delete_from_calibre.py deletes it there at the next deploy.

They live in their own SQLite file (FREEFORM_DB), which the server writes to and
deploy.sh never touches. Highlights are grouped into collections by (kind, title).
app/models reads them through its views, where a collection is a "book" whose id is
the collection id negated.
"""
import contextlib
import os
import sqlite3
import time
import unicodedata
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
    source TEXT,  -- the article a highlight came from, when the collection is a category
    deleted_at REAL  -- when it was put in the trash; NULL if it wasn't
);
CREATE TABLE IF NOT EXISTS note_edits (
    annot_id TEXT PRIMARY KEY,
    note TEXT NOT NULL,  -- '' means the note was removed
    base TEXT NOT NULL   -- Calibre's note when this one was saved, to tell if it changed since
);
CREATE TABLE IF NOT EXISTS calibre_trash (
    annot_id TEXT PRIMARY KEY,
    deleted_at REAL NOT NULL,
    purged INTEGER NOT NULL DEFAULT 0  -- 1: deleted for good, to be deleted from Calibre
);
"""


def _connect():
    path = current_app.config["FREEFORM_DB"]
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    conn.executescript(SCHEMA)
    # Files made before highlights had a source, or a trash, lack the column.
    columns = [row["name"] for row in conn.execute("PRAGMA table_info(highlights)")]
    for name, kind in (("source", "TEXT"), ("deleted_at", "REAL")):
        if name not in columns:
            with contextlib.suppress(sqlite3.OperationalError):  # another worker just added it
                conn.execute(f"ALTER TABLE highlights ADD COLUMN {name} {kind}")
    return conn


def _collection_id(conn, kind, title):
    """The collection of this kind with this title, made if there is none. Capitals don't
    make another one; accents do, since "Resume" and "Résumé" are different titles. The
    exact title wins where there already are two."""
    rows = conn.execute("SELECT id, title FROM collections WHERE kind = ? ORDER BY id", (kind,)).fetchall()
    def key(text):
        return unicodedata.normalize("NFC", text).casefold()

    for same in (lambda other: other == title, lambda other: key(other) == key(title)):
        for row in rows:
            if same(row["title"]):
                return row["id"]
    return conn.execute(
        "INSERT INTO collections (kind, title) VALUES (?, ?)", (kind, title)
    ).lastrowid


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
            " JOIN collections c ON c.id = h.collection_id WHERE h.id = ? AND h.deleted_at IS NULL",
            (highlight_id,),
        ).fetchone()
    return dict(row) if row else None


def update_highlight(highlight_id, kind, title, text, notes=None):
    with closing(_connect()) as conn, conn:
        collection_id = _collection_id(conn, kind, title)
        conn.execute(
            "UPDATE highlights SET collection_id = ?, text = ?, notes = ? WHERE id = ?",
            (collection_id, text, notes or None, highlight_id),
        )
        # A collection holding only this highlight takes the title as typed, to fix its spelling.
        conn.execute(
            "UPDATE collections SET title = ? WHERE id = ?"
            " AND (SELECT count(*) FROM highlights WHERE collection_id = ?) = 1",
            (title, collection_id, collection_id),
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


def trash_highlight(highlight_id):
    with closing(_connect()) as conn, conn:
        conn.execute(
            "UPDATE highlights SET deleted_at = ? WHERE id = ? AND deleted_at IS NULL",
            (time.time(), highlight_id),
        )


def trash_calibre_highlight(annot_id):
    with closing(_connect()) as conn, conn:
        conn.execute(
            "INSERT OR IGNORE INTO calibre_trash (annot_id, deleted_at) VALUES (?, ?)",
            (annot_id, time.time()),
        )


def calibre_trash():
    """What happened to Calibre's highlights here: (annot_id, deleted_at, purged)."""
    if not os.path.exists(current_app.config["FREEFORM_DB"]):
        return []
    with closing(_connect()) as conn:
        return [dict(row) for row in conn.execute(
            "SELECT annot_id, deleted_at, purged FROM calibre_trash"
        )]


def get_trash():
    """The freeform highlights in the trash."""
    if not os.path.exists(current_app.config["FREEFORM_DB"]):
        return []
    with closing(_connect()) as conn:
        rows = conn.execute(
            "SELECT h.id, h.text, h.notes, h.deleted_at, -h.collection_id AS book_id, c.kind, c.title"
            " FROM highlights h JOIN collections c ON c.id = h.collection_id"
            " WHERE h.deleted_at IS NOT NULL"
        ).fetchall()
    return [dict(row) for row in rows]


def restore_highlight(highlight_id):
    """Take a highlight out of the trash. False if it isn't in it."""
    if not os.path.exists(current_app.config["FREEFORM_DB"]):
        return False
    with closing(_connect()) as conn, conn:
        restored = conn.execute(
            "UPDATE highlights SET deleted_at = NULL WHERE id = ? AND deleted_at IS NOT NULL",
            (highlight_id,),
        ).rowcount
        restored += conn.execute(
            "DELETE FROM calibre_trash WHERE annot_id = ? AND NOT purged", (highlight_id,)
        ).rowcount
    return restored > 0


def delete_trashed(highlight_ids):
    """Delete these highlights for good and return the ids that went. Only what is in
    the trash can go."""
    if not os.path.exists(current_app.config["FREEFORM_DB"]):
        return []
    gone = []
    with closing(_connect()) as conn, conn:
        for highlight_id in highlight_ids:
            if conn.execute(
                "DELETE FROM highlights WHERE id = ? AND deleted_at IS NOT NULL", (highlight_id,)
            ).rowcount:
                gone.append(highlight_id)
            elif conn.execute(
                "UPDATE calibre_trash SET purged = 1 WHERE annot_id = ? AND NOT purged", (highlight_id,)
            ).rowcount:
                conn.execute("DELETE FROM note_edits WHERE annot_id = ?", (highlight_id,))
                gone.append(highlight_id)
        _drop_empty_collections(conn)
    return gone


def _drop_empty_collections(conn):
    # A trashed highlight keeps its collection, to be restored into.
    conn.execute("DELETE FROM collections WHERE id NOT IN (SELECT collection_id FROM highlights)")
