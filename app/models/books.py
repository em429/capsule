"""Books and freeform collections, their highlights and the order of a book."""
from itertools import groupby

from app import context
from app.models.db import NOT_ARCHIVED, fetch
from app.models.highlights import filter_annotations, get_highlight_source, highlight_rows, to_annotation
from app.utils import archived_ids_json, load_state


def get_book_info():
    """{book id: (title, authors)} for every book and freeform collection."""
    return {row["id"]: (row["title"], row["authors"] or "")
            for row in fetch("SELECT id, title, authors FROM all_books")}


def get_books_with_annotations():
    query = f"""
    SELECT b.id, b.title, b.kind, b.authors, COUNT(a.id) AS annotation_count
    FROM all_books b
    JOIN all_annotations a ON a.book = b.id
    WHERE a.highlighted_text != ''
      AND {NOT_ARCHIVED}
    GROUP BY b.id, b.title, b.kind, b.authors
    ORDER BY b.title;
    """

    return [
        {
            "book_id": row["id"],
            "book_title": row["title"],
            "annotation_count": row["annotation_count"],
            "kind": row["kind"],
            "authors": row["authors"] or "",
        }
        for row in fetch(query, (archived_ids_json(load_state()),))
    ]


def get_recent_books():
    query = f"""
    WITH RankedBooks AS (
        SELECT
            b.id AS book_id,
            b.title AS book_title,
            MAX(a.timestamp) AS latest_annotation,
            ROW_NUMBER() OVER (ORDER BY MAX(a.timestamp) DESC) AS rank
        FROM
            all_books b
            JOIN all_annotations a ON b.id = a.book
        WHERE
            a.highlighted_text != ''
            AND b.kind = 'book'
            AND {NOT_ARCHIVED}
        GROUP BY
            b.id, b.title
    )
    SELECT book_id, book_title, latest_annotation
    FROM RankedBooks
    WHERE rank <= 3
    ORDER BY latest_annotation DESC;
    """

    return [
        {
            "book_id": row["book_id"],
            "book_title": row["book_title"],
            "latest_annotation": row["latest_annotation"],
        }
        for row in fetch(query, (archived_ids_json(load_state()),))
    ]


def get_book_annotations(book_id, favorite_filter=None, read_filter=None):
    rows = highlight_rows("a.book = ? AND a.highlighted_text != ''", (book_id,), "a.timestamp")
    if not rows:
        return None

    state = load_state()
    annotations = [to_annotation(row, state) for row in rows]

    # Archived rows are dropped here, not in SQL, so a book whose highlights are all
    # archived is an empty page rather than a 404.
    filtered_annotations = filter_annotations(
        [a for a in annotations if not a["is_archived"]], favorite_filter, read_filter
    )

    return {
        "book_title": rows[0]["book_title"],
        "book_id": rows[0]["book_id"],
        "annotations": filtered_annotations,
    }


def _has_position(annotation):
    """Imported and freeform highlights don't say where in the book they are."""
    return annotation["spine_index"] is not None and annotation["start_cfi"] is not None


def book_order(annotation):
    """Sort key for the order of the book. Highlights without a position come last, and
    the time they were made decides between equals."""
    if not _has_position(annotation):
        return (1, (), annotation["timestamp"])
    position = context.position_key(annotation["spine_index"], annotation["start_cfi"])
    return (0, position, annotation["timestamp"])


def group_by_position(annotations):
    """(heading, annotations) pairs in the order of the book, one per chapter, or None
    if nothing has a position. Those without one are listed last."""
    ordered = sorted(annotations, key=book_order)
    placed = [a for a in ordered if _has_position(a)]
    if not placed:
        return None
    groups = [(name, list(run)) for name, run in groupby(placed, key=lambda a: a["chapter_name"])]
    unplaced = ordered[len(placed):]
    if unplaced:
        groups.append(("No position in the book", unplaced))
    # A heading covers everything down to the next one, so a highlight outside any
    # chapter needs its own when there are others.
    if any(name for name, _ in groups):
        groups = [(name or "No chapter", run) for name, run in groups]
    return groups


def get_saved_place(book_id):
    """The highlight of this book that focused view last stepped to, or None. Looked up
    across the whole book: the filters or the archive may have hidden it since."""
    state = load_state()
    rows = fetch(
        "SELECT a.id FROM all_annotations a WHERE a.book = ? AND a.highlighted_text != '';",
        (book_id,),
    )
    places = [
        (state[row["id"]]["place"], row["id"]) for row in rows if "place" in state.get(row["id"], {})
    ]
    return get_highlight_source(max(places)[1]) if places else None
