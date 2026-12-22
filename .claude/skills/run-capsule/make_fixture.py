"""Write a small Calibre-shaped metadata.db, and book text for the context view.

Usage: venv/bin/python .claude/skills/run-capsule/make_fixture.py <path-to-new-db> <path-to-new-context-db>

Reuses the fixture builder from tests/test_app.py so the browser run and the
unit tests share one definition of the sample library.
"""
import os
import sqlite3
import sys
from contextlib import closing

repo = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", ".."))
sys.path.insert(0, repo)

from app import context  # noqa: E402
from tests.test_app import BOOK_TWO, create_database  # noqa: E402


def create_context(path):
    """Made-up text around Book Two's highlights, so they can be opened in context."""
    blocks = [["/2/4/2", 1, "A made-up chapter"]]
    for number, text in enumerate(
        ["The first paragraph sets the scene.", "Highlight with a note",
         "A paragraph between the two highlights.", "Favorited highlight",
         "The last paragraph closes the chapter."], start=2):
        blocks.append([f"/2/4/{number * 2}", 0, text])
    with closing(sqlite3.connect(path)) as conn, conn:
        conn.executescript(context.SCHEMA)
        conn.execute("INSERT INTO books VALUES (?, 'EPUB', 0, 0, ?)", (BOOK_TWO, context.EXTRACTOR_VERSION))
        conn.execute("INSERT INTO sections VALUES (?, 'EPUB', 1, ?)", (BOOK_TWO, context.pack_blocks(blocks)))
        # Long chapters on both sides, for "show earlier" and "show later".
        for spine_index, name in ((0, "Earlier"), (2, "Later")):
            chapter = [[f"/2/4/{n * 2}", 0, f"{name} chapter, paragraph {n}. " + "Filler words go here. " * 6]
                       for n in range(1, 16)]
            conn.execute("INSERT INTO sections VALUES (?, 'EPUB', ?, ?)",
                         (BOOK_TWO, spine_index, context.pack_blocks(chapter)))

if __name__ == "__main__":
    create_database(sys.argv[1])
    create_context(sys.argv[2])
    print(f"fixture library written to {sys.argv[1]}")
