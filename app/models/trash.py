"""What is in the trash."""
import json

from app import freeform
from app.models.db import fetch


def _library_highlights(annot_ids):
    """These highlights as they are in the library, whether or not Capsule hides them.
    Ones Calibre no longer has are missing."""
    return fetch(
        """
        SELECT a.annot_id AS id, a.book AS book_id, b.title,
               JSON_EXTRACT(a.annot_data, '$.highlighted_text') AS text,
               JSON_EXTRACT(a.annot_data, '$.notes') AS notes
        FROM main.annotations a
        JOIN main.books b ON b.id = a.book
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
        mark = marks[row["id"]]
        notes = row["notes"] if mark["note"] is None else mark["note"]
        items.append({**dict(row), "notes": notes, "kind": "book", "deleted_at": mark["deleted_at"]})
    return sorted(items, key=lambda item: item["deleted_at"], reverse=True)


def count_awaiting_calibre():
    """Highlights deleted for good that the library still has."""
    return len(_library_highlights([m["annot_id"] for m in freeform.calibre_trash() if m["purged"]]))
