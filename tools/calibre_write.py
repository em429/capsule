"""Add highlights and notes to a Calibre library through Calibre's own API.

Run by import_readwise.py inside Calibre's Python:
    calibre-debug -e tools/calibre_write.py -- plan.json

New highlights go under their own annotation user, "readwise". The viewer only
rewrites the "viewer" user's rows, so it leaves these alone. A note is added to an
existing highlight by updating that one row, whoever it belongs to.
"""
import json
import sys

from calibre.db.legacy import LibraryDatabase


def add_notes(db, notes):
    """Put a note on each of these highlights, unless it has one by now.
    A note of only blank space or dots counts as none."""
    updates, books = {}, set()
    for annot_id, note in notes.items():
        rows = list(db.backend.execute(
            "SELECT id, book, annot_data FROM annotations"
            " WHERE annot_type = 'highlight' AND user != 'readwise' AND annot_id = ?", (annot_id,)))
        for row_id, book_id, data in rows:
            annotation = json.loads(data)
            if not annotation.get("removed") and not (annotation.get("notes") or "").strip(" \t\r\n."):
                annotation["notes"] = note
                updates[row_id] = annotation
                books.add(book_id)
    # Also sets the timestamp to now, so an older copy cached by the viewer doesn't win.
    db.update_annotations(updates)
    for book_id in books:  # so Calibre refreshes its metadata.opf backup
        db.backend.execute("INSERT OR IGNORE INTO annotations_dirtied (book) VALUES (?)", (book_id,))
    return len(updates)


def main(plan_path):
    with open(plan_path, encoding="utf-8") as f:
        plan = json.load(f)
    db = LibraryDatabase(plan["library"]).new_api
    for book in plan["books"]:
        db.merge_annotations_for_book(
            book["book_id"], book["format"], book["annotations"],
            user_type="local", user="readwise",
        )
    print(f"wrote {len(plan['books'])} books, added {add_notes(db, plan['notes'])} of {len(plan['notes'])} notes")


main(sys.argv[-1])
