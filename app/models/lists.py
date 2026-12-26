"""Lists that cross books: favorites, archived, freeform, notes, search, focused view and exports."""
import json

from app.models.books import book_order, get_book_info
from app.models.db import NOT_ARCHIVED, fetch, folded_cache
from app.models.highlights import (
    filter_annotation,
    filter_annotations,
    group_by_book,
    highlight_rows,
    matches_filters,
    to_annotation,
)
from app.models.tags import tagged_ids
from app.utils import (
    archived_ids_json,
    fold_text,
    load_state,
    not_resurfaced_ids_json,
    read_count,
    read_flags,
)


def get_favorited_annotations():
    state = load_state()
    rows = highlight_rows(
        f"a.highlighted_text != '' AND {NOT_ARCHIVED}",
        (archived_ids_json(state),),
        "b.title, a.timestamp",
    )
    return group_by_book(rows, state, lambda annotation: annotation["is_favorite"])


def get_archived_annotations():
    """Archived highlights grouped by book. Not filtered, like the favorites page."""
    state = load_state()
    rows = highlight_rows(
        "a.highlighted_text != '' AND a.id IN (SELECT value FROM json_each(?))",
        (archived_ids_json(state),),
        "b.title, a.timestamp",
    )
    return group_by_book(rows, state)


def get_freeform_annotations(favorite_filter=None):
    """Freeform highlights grouped by collection."""
    state = load_state()
    rows = highlight_rows(
        f"b.id < 0 AND {NOT_ARCHIVED}",
        (archived_ids_json(state),),
        "b.kind, b.title, a.timestamp",
    )
    return group_by_book(
        rows, state, lambda annotation: filter_annotation(annotation, favorite_filter, None)
    )


def get_highlights_with_notes(favorite_filter=None, read_filter=None):
    state = load_state()
    rows = highlight_rows(
        f"a.highlighted_text != '' AND a.notes != '' AND {NOT_ARCHIVED}",
        (archived_ids_json(state),),
        "b.title, a.timestamp",
    )
    return group_by_book(
        rows, state, lambda annotation: filter_annotation(annotation, favorite_filter, read_filter)
    )


def search_annotations(term="", book_ids=None, favorite_filter=None, read_filter=None,
                       match_authors=False):
    """Newest-first highlights whose text or notes contain `term` (ignoring case and accents),
    limited to `book_ids` when given. With match_authors, highlights from books whose
    author name contains `term` match too. An empty term matches every highlight, so
    a book alone can be browsed."""
    term = term.strip()
    if term:
        folded_cache.get()  # for fold() in the query
    conditions = ["a.highlighted_text != ''"]
    params = []

    if term:
        columns = ["a.highlighted_text", "a.notes", "a.capsule_note"]
        if match_authors:
            columns.append("b.authors")
        matches = [f"instr(fold({column}), ?) > 0" for column in columns]
        params += [fold_text(term)] * len(columns)
        conditions.append(f"({' OR '.join(matches)})")

    if book_ids is not None:
        conditions.append("a.book IN (SELECT value FROM json_each(?))")
        params.append(json.dumps(book_ids))

    state = load_state()
    conditions.append(NOT_ARCHIVED)
    params.append(archived_ids_json(state))

    rows = highlight_rows(" AND ".join(conditions), params, "a.timestamp DESC, b.title")
    return filter_annotations([to_annotation(row, state) for row in rows], favorite_filter, read_filter)


def get_focus_sequence(favorite_filter=None):
    """What focused view of all books steps through, newest first: ids and timestamps
    only, since building every highlight to show one is too slow. Archived and
    vocabulary highlights are left out."""
    query = f"""
    SELECT a.id, a.timestamp
    FROM all_annotations a
    JOIN all_books b ON a.book = b.id
    WHERE a.highlighted_text != ''
      AND {NOT_ARCHIVED}
    ORDER BY a.timestamp DESC, b.title;
    """

    state = load_state()
    return [
        {"id": row["id"], "timestamp": row["timestamp"]}
        for row in fetch(query, (not_resurfaced_ids_json(state),))
        if matches_filters(*read_flags(state, row["id"]), favorite_filter, None)
    ]


def get_export_books(book_id=None, tag=None):
    """Every highlight, or those of one book or with one tag, as what an export holds:
    books by title, each in the order of the book. Archived and vocabulary highlights are
    in it, since an export is a copy of everything; the trash isn't. Filters don't apply."""
    state = load_state()
    conditions, params = ["a.highlighted_text != ''"], []
    if book_id is not None:
        conditions.append("a.book = ?")
        params.append(book_id)
    if tag is not None:
        conditions.append("a.id IN (SELECT value FROM json_each(?))")
        params.append(json.dumps(tagged_ids(state, tag)))
    rows = highlight_rows(" AND ".join(conditions), params, "b.title, b.id, a.timestamp")
    # A highlight can have a row per Calibre user.
    rows = list({row["id"]: row for row in rows}.values())
    info = get_book_info()
    books = []
    for found_id, book in group_by_book(rows, state).items():
        books.append({
            "title": book["book_title"],
            "authors": info[found_id][1],
            "kind": book["kind"],
            "highlights": [
                {
                    "id": a["id"],
                    "text": a["text"],
                    "note": a["notes"] or "",
                    "capsule_note": a["capsule_note"] or "",
                    "chapter": a["chapter_name"],
                    "highlighted_at": a["timestamp"],
                    "favorite": a["is_favorite"],
                    "archived": a["is_archived"],
                    "tags": a["tags"],
                    "last_read": a["last_read"],
                    "read_count": read_count(state, a["id"]),
                }
                for a in sorted(book["annotations"], key=book_order)
            ],
        })
    return books
