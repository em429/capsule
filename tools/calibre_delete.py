"""Delete highlights from a Calibre library through Calibre's own API.

Run by delete_from_calibre.py inside Calibre's Python:
    calibre-debug -e tools/calibre_delete.py -- plan.json

Calibre erases the text and note and keeps an empty "removed" marker, so a viewer
holding an old copy doesn't bring the highlight back. Every user's copy goes.
"""
import json
import sys

from calibre.db.legacy import LibraryDatabase


def main(plan_path):
    with open(plan_path, encoding="utf-8") as f:
        plan = json.load(f)
    db = LibraryDatabase(plan["library"]).new_api
    rows = [list(row) for row in db.backend.execute(
        "SELECT id, book, annot_id FROM annotations WHERE annot_type = 'highlight'")]
    wanted = set(plan["annot_ids"])
    doomed = [(row_id, book_id) for row_id, book_id, annot_id in rows if annot_id in wanted]
    db.delete_annotations([row_id for row_id, _ in doomed])
    for book_id in {book_id for _, book_id in doomed}:  # so Calibre refreshes its metadata.opf backup
        db.backend.execute("INSERT OR IGNORE INTO annotations_dirtied (book) VALUES (?)", (book_id,))


main(sys.argv[-1])
