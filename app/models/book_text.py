"""The extracted text of books, for the context view."""
import os
import sqlite3
from contextlib import closing

from flask import current_app

from app import context
from app.models.db import read_only_uri


def _context_db():
    """A read-only connection to the extracted book text, or None if there is none."""
    path = current_app.config["CONTEXT_DB"]
    if not os.path.exists(path):
        return None
    return sqlite3.connect(read_only_uri(path), uri=True)


def get_context_books():
    """Ids of the books whose text has been extracted."""
    conn = _context_db()
    if conn is None:
        return frozenset()
    with closing(conn):
        return frozenset(book_id for book_id, _ in context.stored_books(conn))


def get_book_sections(book_id, fmt):
    conn = _context_db()
    if conn is None:
        return []
    with closing(conn):
        return context.load_sections(conn, book_id, fmt)
