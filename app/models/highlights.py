"""The one shape a highlight has, loading highlights, and the filter rule."""
from contextlib import closing

from app.models import db
from app.models.db import fetch
from app.utils import chapter_array_to_str, load_state, read_archived, read_flags, read_tags


def highlight_rows(where, params=(), order=""):
    """Rows of highlights joined to their books, with every column `to_annotation` reads."""
    return fetch(
        f"""
        SELECT a.id, a.highlighted_text, a.notes, a.capsule_note, a.calibre_note, a.format,
               a.spine_index, a.start_cfi, a.chapter_array, a.timestamp,
               b.id AS book_id, b.title AS book_title, b.kind
        FROM all_annotations a
        JOIN all_books b ON a.book = b.id
        WHERE {where}
        {f"ORDER BY {order}" if order else ""};
        """,
        params,
    )


def to_annotation(row, state):
    """The one shape a highlight has for templates. A new field is added here, and to
    `highlight_rows` if it comes from the database."""
    is_fav, last_read = read_flags(state, row["id"])
    return {
        "id": row["id"],
        "book_id": row["book_id"],
        "book_title": row["book_title"],
        "text": row["highlighted_text"],
        "notes": row["notes"],
        "capsule_note": row["capsule_note"],
        "format": row["format"],
        "spine_index": row["spine_index"],
        "start_cfi": row["start_cfi"],
        "timestamp": row["timestamp"],
        "chapter_name": chapter_array_to_str(row["chapter_array"]),
        "is_favorite": is_fav,
        "last_read": last_read,
        "is_archived": read_archived(state, row["id"]),
        "tags": read_tags(state, row["id"]),
    }


def group_by_book(rows, state, keep=lambda annotation: True):
    """{book id: {book_title, kind, annotations}} for the highlights `keep` accepts, in
    the order of the rows. A book with none of them is left out."""
    books = {}
    for row in rows:
        annotation = to_annotation(row, state)
        if not keep(annotation):
            continue
        book = books.setdefault(
            row["book_id"], {"book_title": row["book_title"], "kind": row["kind"], "annotations": []}
        )
        book["annotations"].append(annotation)
    return books


def annotations_by_ids(annotation_ids):
    """Load full annotation dicts for the given ids, returned in the same order."""
    if not annotation_ids:
        return []

    placeholders = ",".join("?" for _ in annotation_ids)
    found = highlight_rows(f"a.id IN ({placeholders})", annotation_ids)
    rows = {row["id"]: row for row in found}
    state = load_state()

    # Missing: deleted from Calibre. Archived: a stored digest can name highlights
    # that were archived after it was picked.
    return [
        to_annotation(rows[annotation_id], state)
        for annotation_id in annotation_ids
        if annotation_id in rows and not read_archived(state, annotation_id)
    ]


def get_highlight_source(annotation_id):
    """One highlight by id, or None, with `calibre_note` as well, and its format for
    finding it in the book's text. The filters don't apply and archived highlights are
    included: this is only asked for one the user tapped."""
    rows = highlight_rows("a.id = ? AND a.highlighted_text != ''", (annotation_id,))
    if not rows:
        return None
    return {**to_annotation(rows[0], load_state()), "calibre_note": rows[0]["calibre_note"]}


def filter_annotations(annotations, favorite_filter, read_filter):
    return [
        annotation for annotation in annotations
        if filter_annotation(annotation, favorite_filter, read_filter)
    ]


def filter_annotation(annotation, favorite_filter, read_filter):
    return matches_filters(
        annotation["is_favorite"], annotation["last_read"], favorite_filter, read_filter
    )


def matches_filters(is_favorite_value, last_read, favorite_filter, read_filter):
    """The single rule for the favorite and read filters. None means the filter is off."""
    if favorite_filter is not None and bool(is_favorite_value) != favorite_filter:
        return False
    if read_filter is not None and bool(last_read) != read_filter:
        return False
    return True


def pick_matching_ids(query, params, favorite_filter, read_filter, count):
    """Run a query that returns annotation ids in the order wanted, and keep the
    first `count` ids that pass the filters. Loads the state file once, and stops
    reading candidate rows as soon as enough have matched."""
    state = load_state()
    picked_ids = []

    with closing(db.get_db_connection()) as conn:
        for row in conn.execute(query, params):
            is_fav, last_read = read_flags(state, row["id"])
            if matches_filters(is_fav, last_read, favorite_filter, read_filter):
                picked_ids.append(row["id"])
                if len(picked_ids) == count:
                    break
    return picked_ids
