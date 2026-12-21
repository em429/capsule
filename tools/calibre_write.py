"""Add highlights to a Calibre library through Calibre's own API.

Run by import_readwise.py inside Calibre's Python:
    calibre-debug -e tools/calibre_write.py -- plan.json

The highlights go under their own annotation user, "readwise". The viewer only
rewrites the "viewer" user's rows, so it leaves these alone.
"""
import json
import sys

from calibre.db.legacy import LibraryDatabase


def main(plan_path):
    with open(plan_path, encoding="utf-8") as f:
        plan = json.load(f)
    db = LibraryDatabase(plan["library"]).new_api
    for book in plan["books"]:
        db.merge_annotations_for_book(
            book["book_id"], book["format"], book["annotations"],
            user_type="local", user="readwise",
        )
    print(f"wrote {len(plan['books'])} books")


main(sys.argv[-1])
