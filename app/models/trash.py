"""What is in the trash."""
import json

from app import freeform
from app.models.db import fetch, note_columns


def _library_highlights(annot_ids):
    """These highlights as they are in the library, whether or not Capsule hides them.
    Ones Calibre no longer has are missing."""
    if not annot_ids:
        return []
    # A trash mark is in FREEFORM_DB, so the file is attached and has note_edits.
    notes, _ = note_columns("JSON_EXTRACT(a.annot_data, '$.notes')")
    return fetch(
        f"""
        SELECT a.annot_id AS id, a.book AS book_id, b.title,
               JSON_EXTRACT(a.annot_data, '$.highlighted_text') AS text,
               {notes} AS notes
        FROM main.annotations a
        JOIN main.books b ON b.id = a.book
        LEFT JOIN freeform.note_edits e ON e.annot_id = a.annot_id
        WHERE a.annot_id IN (SELECT value FROM json_each(?))
          AND JSON_EXTRACT(a.annot_data, '$.highlighted_text') != ''
        GROUP BY a.annot_id;
        """,
        (json.dumps(annot_ids),),
    )


def get_trash_items():
    """Everything in the trash, freeform and Calibre's, the latest deleted first."""
    marks = {m["annot_id"]: m for m in freeform.calibre_trash() if not m["purged"]}
    items = freeform.get_trash()
    for row in _library_highlights(list(marks)):
        items.append({**dict(row), "kind": "book", "deleted_at": marks[row["id"]]["deleted_at"]})
    return sorted(items, key=lambda item: item["deleted_at"], reverse=True)


def count_awaiting_calibre():
    """Highlights deleted for good that the library still has."""
    return len(_library_highlights([m["annot_id"] for m in freeform.calibre_trash() if m["purged"]]))
