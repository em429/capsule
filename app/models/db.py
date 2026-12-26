"""The connection to the library, the views every query reads, and search's folded text."""
import os
import sqlite3
import threading
from contextlib import closing
from pathlib import Path

from flask import current_app

from app.utils import file_version, fold_text


# Archived highlights are hidden everywhere except the archived page. Every query that
# lists or counts highlights ends its WHERE with this and passes archived_ids_json(state).
# It is applied in SQL so that counts, grouping and LIMITs never see archived rows.
NOT_ARCHIVED = "a.id NOT IN (SELECT value FROM json_each(?))"


def read_only_uri(path):
    # as_uri() escapes characters such as '?' and '#' in the path,
    # which a plain f-string would let break the URI.
    return f"{Path(os.path.abspath(path)).as_uri()}?mode=ro"


def get_db_connection():
    conn = sqlite3.connect(read_only_uri(current_app.config["DB_PATH"]), uri=True)
    conn.row_factory = sqlite3.Row
    # LIKE and lower() only ignore case for ASCII and never ignore accents.
    conn.create_function("fold", 1, _fold, deterministic=True)
    _create_views(conn)
    return conn


def note_columns(calibre_note):
    """SQL for a Calibre highlight's `notes` and `capsule_note`, given its note in Calibre
    and freeform.note_edits joined as `e`."""
    now = f"trim(coalesce({calibre_note}, ''), ' ' || char(9, 10, 13))"
    unchanged = f"(coalesce({calibre_note}, '') = e.base OR {now} = '')"
    notes = f"iif(e.annot_id IS NOT NULL AND {unchanged}, e.note, {calibre_note})"
    capsule_note = f"iif(NOT {unchanged} AND e.note != '' AND e.note != {now}, e.note, NULL)"
    return notes, capsule_note


def _create_views(conn):
    """Every query reads these two temporary views, never the Calibre tables directly.

    A highlight's `id` is Calibre's annot_id (the highlight's uuid), not the row id:
    Calibre deletes and re-inserts a book's rows whenever the viewer saves, so row ids
    change, and anything keyed on them (favorites, read marks) would detach.

    Calibre keeps a row per user, so one id can have several. A deletion leaves a row
    without text, even where another user's copy still has it; those are left out, or a
    lookup by id can land on one."""
    # Calibre stores a comma inside an author's name as '|'.
    books = """
        SELECT id, title, 'book' AS kind,
               (SELECT REPLACE(GROUP_CONCAT(au.name, ' & '), '|', ',')
                FROM main.books_authors_link l
                JOIN main.authors au ON au.id = l.author
                WHERE l.book = bk.id) AS authors
        FROM main.books bk
        """
    # Freeform collections appear as books with negative ids. The file only exists
    # once something has been added to it.
    freeform = current_app.config["FREEFORM_DB"]
    attached = os.path.exists(freeform)
    edits, hidden = False, ""
    if attached:
        conn.execute("ATTACH DATABASE ? AS freeform", (read_only_uri(freeform),))
        # A file that hasn't been written to since the table was added doesn't have it.
        edits = conn.execute(
            "SELECT 1 FROM freeform.sqlite_master WHERE type = 'table' AND name = 'note_edits'"
        ).fetchone() is not None
        # Calibre highlights in the trash, or deleted from it and not yet from the library.
        if conn.execute(
            "SELECT 1 FROM freeform.sqlite_master WHERE type = 'table' AND name = 'calibre_trash'"
        ).fetchone() is not None:
            hidden = "AND a.annot_id NOT IN (SELECT annot_id FROM freeform.calibre_trash)"

    # A note saved in Capsule stands in for Calibre's, until Calibre's changes to something
    # else. Then Calibre's is shown, and Capsule's is kept beside it as `capsule_note`.
    calibre_note = "JSON_EXTRACT(a.annot_data, '$.notes')"
    notes, capsule_note, join = calibre_note, "NULL", ""
    if edits:
        notes, capsule_note = note_columns(calibre_note)
        join = "LEFT JOIN freeform.note_edits e ON e.annot_id = a.annot_id"
    annotations = f"""
        SELECT a.annot_id AS id, a.book, a.format, a.timestamp,
               JSON_EXTRACT(a.annot_data, '$.highlighted_text') AS highlighted_text,
               {notes} AS notes,
               {capsule_note} AS capsule_note,
               {calibre_note} AS calibre_note,
               JSON_EXTRACT(a.annot_data, '$.spine_index') AS spine_index,
               JSON_EXTRACT(a.annot_data, '$.start_cfi') AS start_cfi,
               JSON_EXTRACT(a.annot_data, '$.toc_family_titles') AS chapter_array
        FROM main.annotations a
        {join}
        WHERE JSON_EXTRACT(a.annot_data, '$.highlighted_text') != '' {hidden}
        """

    if attached:
        # A highlight's source takes the chapter's place. A file that hasn't been
        # written to since a column was added doesn't have it yet.
        columns = [row[1] for row in conn.execute("PRAGMA freeform.table_info(highlights)")]
        # The trash is left out, and so is a collection with everything in it.
        live, live_collections = "", ""
        if "deleted_at" in columns:
            live = "WHERE deleted_at IS NULL"
            live_collections = f"WHERE id IN (SELECT collection_id FROM freeform.highlights {live})"
        books += f" UNION ALL SELECT -id, title, kind, NULL FROM freeform.collections {live_collections}"
        source = "iif(source IS NULL, NULL, json_array(source))" if "source" in columns else "NULL"
        annotations += f"""
            UNION ALL
            SELECT id, -collection_id, NULL, timestamp, text, notes, NULL, NULL, NULL, NULL, {source}
            FROM freeform.highlights
            {live}
            """

    conn.execute(f"CREATE TEMP VIEW all_books AS {books}")
    conn.execute(f"CREATE TEMP VIEW all_annotations AS {annotations}")


def fetch(query, params=()):
    """Run a query and return every row. Closes the connection when done.

    `with conn:` on a sqlite3 connection only commits; it does not close it.
    """
    with closing(get_db_connection()) as conn:
        return conn.execute(query, params).fetchall()


def check_library():
    """Raise if highlights can't be read, for the health check."""
    fetch("SELECT 1 FROM all_annotations LIMIT 1")


class LibraryCache:
    """Something worked out from every highlight, too slow to repeat on each page view. It is
    kept in memory until the library or the freeform store changes on disk. Safe to use from
    several threads: it is built by one at a time and swapped in one assignment."""

    def __init__(self, build):
        self._build = build
        self._lock = threading.Lock()
        self.entry = (None, None)  # (versions of the files it was built from, the value)

    def get(self):
        if self.entry[0] != self._version():
            with self._lock:
                # Taken before reading, so a change made meanwhile is picked up next time.
                version = self._version()
                if self.entry[0] != version:
                    self.entry = (version, self._build())
        return self.entry[1]

    @staticmethod
    def _version():
        return tuple(file_version(current_app.config[name]) for name in ("DB_PATH", "FREEFORM_DB"))


def _build_folded_text():
    """{text: the same without case and accents} for everything search looks in."""
    rows = fetch(
        """
        SELECT a.highlighted_text, a.notes, a.capsule_note, b.authors
        FROM all_annotations a
        JOIN all_books b ON a.book = b.id
        WHERE a.highlighted_text != '';
        """
    )
    return {text: fold_text(text) for row in rows for text in row if text}


folded_cache = LibraryCache(_build_folded_text)


def _fold(text):
    """fold_text, looked up where it has been worked out before. Keyed by the text itself,
    so an out of date cache is only slower, never wrong."""
    folded = (folded_cache.entry[1] or {}).get(text)
    return fold_text(text) if folded is None else folded
