import calendar
import os
import random
import sqlite3
from contextlib import closing
from datetime import datetime, timedelta
from pathlib import Path

from flask import current_app

from app.utils import chapter_array_to_str, load_state, read_flags


RANDOM_PICK_COUNT = 3


def get_db_connection():
    # Read-only. as_uri() escapes characters such as '?' and '#' in the path,
    # which a plain f-string would let break the URI.
    path = Path(os.path.abspath(current_app.config["DB_PATH"])).as_uri()
    conn = sqlite3.connect(f"{path}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    return conn


def _fetch(query, params=()):
    """Run a query and return every row. Closes the connection when done.

    `with conn:` on a sqlite3 connection only commits; it does not close it.
    """
    with closing(get_db_connection()) as conn:
        return conn.execute(query, params).fetchall()


def years_before(moment, years):
    """Return the same calendar date `years` years earlier.

    Feb 29 maps to Feb 28 when the target year is not a leap year.
    """
    year = moment.year - years
    day = min(moment.day, calendar.monthrange(year, moment.month)[1])
    return moment.replace(year=year, day=day)


def get_random_annotations(favorite_filter=None, read_filter=None):
    # Favorite and read state live outside the Calibre DB, so filter the full
    # candidate list before taking the sample rather than after a LIMIT.
    return _get_annotations_by_ids(
        _pick_matching_ids(
            """
            SELECT a.id
            FROM annotations a
            JOIN books b ON a.book = b.id
            WHERE JSON_EXTRACT(a.annot_data, '$.highlighted_text') != ''
            ORDER BY RANDOM();
            """,
            (),
            favorite_filter,
            read_filter,
            RANDOM_PICK_COUNT,
        )
    )


def get_books_with_annotations():
    query = """
    SELECT b.id, b.title, COUNT(a.id) AS annotation_count
    FROM books b
    JOIN annotations a ON a.book = b.id
    WHERE JSON_EXTRACT(a.annot_data, '$.highlighted_text') != ''
    GROUP BY b.id, b.title
    ORDER BY b.title;
    """

    return [
        {
            "book_id": row["id"],
            "book_title": row["title"],
            "annotation_count": row["annotation_count"],
        }
        for row in _fetch(query)
    ]


def get_book_annotations(book_id, favorite_filter=None, read_filter=None):
    query = """
    SELECT a.id, JSON_EXTRACT(a.annot_data, '$.highlighted_text') as highlighted_text,
           JSON_EXTRACT(a.annot_data, '$.notes') as notes,
           JSON_EXTRACT(a.annot_data, '$.spine_index') as spine_index,
           JSON_EXTRACT(a.annot_data, '$.start_cfi') as start_cfi,
           JSON_EXTRACT(a.annot_data, '$.toc_family_titles') as chapter_array,
           a.timestamp, b.title, b.id as book_id
    FROM annotations a
    JOIN books b ON a.book = b.id
    WHERE a.book = ? AND JSON_EXTRACT(a.annot_data, '$.highlighted_text') != ''
    ORDER BY a.timestamp;
    """

    rows = _fetch(query, (book_id,))
    if not rows:
        return None

    state = load_state()
    annotations = []
    for row in rows:
        is_fav, last_read = read_flags(state, row["id"])
        annotations.append(
            {
                "book_title": rows[0]["title"],
                "book_id": rows[0]["book_id"],
                "id": row["id"],
                "text": row["highlighted_text"],
                "notes": row["notes"],
                "spine_index": row["spine_index"],
                "start_cfi": row["start_cfi"],
                "timestamp": row["timestamp"],
                "chapter_name": chapter_array_to_str(row["chapter_array"]),
                "is_favorite": is_fav,
                "last_read": last_read,
            }
        )

    filtered_annotations = filter_annotations(annotations, favorite_filter, read_filter)

    return {
        "book_title": rows[0]["title"],
        "book_id": rows[0]["book_id"],
        "annotations": filtered_annotations,
    }


def get_favorited_annotations():
    query = """
    SELECT a.id, JSON_EXTRACT(a.annot_data, '$.highlighted_text') as highlighted_text,
           JSON_EXTRACT(a.annot_data, '$.notes') as notes,
           JSON_EXTRACT(a.annot_data, '$.spine_index') as spine_index,
           JSON_EXTRACT(a.annot_data, '$.start_cfi') as start_cfi,
           JSON_EXTRACT(a.annot_data, '$.toc_family_titles') as chapter_array,
           a.timestamp, b.id as book_id, b.title as book_title
    FROM annotations a
    JOIN books b ON a.book = b.id
    WHERE JSON_EXTRACT(a.annot_data, '$.highlighted_text') != ''
    ORDER BY b.title, a.timestamp;
    """

    rows = _fetch(query)
    state = load_state()

    favorited_annotations = {}

    for row in rows:
        is_fav, last_read = read_flags(state, row["id"])
        if not is_fav:
            continue
        book_id = row["book_id"]
        if book_id not in favorited_annotations:
            favorited_annotations[book_id] = {
                "book_title": row["book_title"],
                "annotations": [],
            }
        favorited_annotations[book_id]["annotations"].append(
            {
                "id": row["id"],
                "book_id": row["book_id"],
                "text": row["highlighted_text"],
                "notes": row["notes"],
                "spine_index": row["spine_index"],
                "start_cfi": row["start_cfi"],
                "timestamp": row["timestamp"],
                "is_favorite": True,
                "last_read": last_read,
                "chapter_name": chapter_array_to_str(row["chapter_array"]),
            }
        )

    return favorited_annotations


def get_all_annotations(favorite_filter=None, read_filter=None):
    query = """
    SELECT a.id, JSON_EXTRACT(a.annot_data, '$.highlighted_text') as highlighted_text,
           JSON_EXTRACT(a.annot_data, '$.notes') as notes,
           JSON_EXTRACT(a.annot_data, '$.spine_index') as spine_index,
           JSON_EXTRACT(a.annot_data, '$.start_cfi') as start_cfi,
           JSON_EXTRACT(a.annot_data, '$.toc_family_titles') as chapter_array,
           a.timestamp, b.id as book_id, b.title as book_title
    FROM annotations a
    JOIN books b ON a.book = b.id
    WHERE JSON_EXTRACT(a.annot_data, '$.highlighted_text') != ''
    ORDER BY a.timestamp DESC, b.title;
    """

    rows = _fetch(query)
    state = load_state()

    annotations = []
    for row in rows:
        is_fav, last_read = read_flags(state, row["id"])
        annotations.append(
            {
                "id": row["id"],
                "text": row["highlighted_text"],
                "notes": row["notes"],
                "spine_index": row["spine_index"],
                "start_cfi": row["start_cfi"],
                "timestamp": row["timestamp"],
                "book_id": row["book_id"],
                "book_title": row["book_title"],
                "chapter_name": chapter_array_to_str(row["chapter_array"]),
                "is_favorite": is_fav,
                "last_read": last_read,
            }
        )

    return filter_annotations(annotations, favorite_filter, read_filter)


def get_recent_books():
    query = """
    WITH RankedBooks AS (
        SELECT
            b.id AS book_id,
            b.title AS book_title,
            MAX(a.timestamp) AS latest_annotation,
            ROW_NUMBER() OVER (ORDER BY MAX(a.timestamp) DESC) AS rank
        FROM
            books b
            JOIN annotations a ON b.id = a.book
        WHERE
            JSON_EXTRACT(a.annot_data, '$.highlighted_text') != ''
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
        for row in _fetch(query)
    ]


def get_flashback_annotations(favorite_filter=None, read_filter=None):
    years_ago = random.choice([1, 2, 3])
    current_date = datetime.now()
    target_date = years_before(current_date, years_ago)
    date_range = 10  # Days before and after the target date

    start_date = target_date - timedelta(days=date_range)
    end_date = target_date + timedelta(days=date_range)

    picked_ids = _pick_matching_ids(
        """
        SELECT a.id
        FROM annotations a
        JOIN books b ON a.book = b.id
        WHERE JSON_EXTRACT(a.annot_data, '$.highlighted_text') != ''
          AND a.timestamp BETWEEN ? AND ?
        ORDER BY RANDOM();
        """,
        (start_date.timestamp(), end_date.timestamp()),
        favorite_filter,
        read_filter,
        1,
    )

    flashback_books = [
        {**annotation, "annotation_id": annotation["id"]}
        for annotation in _get_annotations_by_ids(picked_ids)
    ]

    return {"years_ago": years_ago, "books": flashback_books}


def get_highlights_with_notes(favorite_filter=None, read_filter=None):
    query = """
    SELECT a.id, JSON_EXTRACT(a.annot_data, '$.highlighted_text') as highlighted_text,
           JSON_EXTRACT(a.annot_data, '$.notes') as notes,
           JSON_EXTRACT(a.annot_data, '$.spine_index') as spine_index,
           JSON_EXTRACT(a.annot_data, '$.start_cfi') as start_cfi,
           JSON_EXTRACT(a.annot_data, '$.toc_family_titles') as chapter_array,
           a.timestamp, b.id as book_id, b.title as book_title
    FROM annotations a
    JOIN books b ON a.book = b.id
    WHERE JSON_EXTRACT(a.annot_data, '$.highlighted_text') != ''
      AND JSON_EXTRACT(a.annot_data, '$.notes') != ''
    ORDER BY b.title, a.timestamp;
    """

    rows = _fetch(query)
    state = load_state()

    highlights_with_notes = {}

    for row in rows:
        is_fav, last_read = read_flags(state, row["id"])
        annotation = {
            "id": row["id"],
            "book_id": row["book_id"],
            "text": row["highlighted_text"],
            "notes": row["notes"],
            "spine_index": row["spine_index"],
            "start_cfi": row["start_cfi"],
            "timestamp": row["timestamp"],
            "is_favorite": is_fav,
            "last_read": last_read,
            "chapter_name": chapter_array_to_str(row["chapter_array"]),
        }

        if filter_annotation(annotation, favorite_filter, read_filter):
            book_id = row["book_id"]
            if book_id not in highlights_with_notes:
                highlights_with_notes[book_id] = {
                    "book_title": row["book_title"],
                    "annotations": [],
                }
            highlights_with_notes[book_id]["annotations"].append(annotation)

    return highlights_with_notes


def _escape_like(term):
    return term.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def search_annotations(term="", book_id=None, favorite_filter=None, read_filter=None):
    """Newest-first highlights whose text or notes contain `term` (case-insensitive),
    limited to `book_id` when given. An empty term matches every highlight, so a
    book alone can be browsed."""
    term = term.strip()
    conditions = ["JSON_EXTRACT(a.annot_data, '$.highlighted_text') != ''"]
    params = []

    if term:
        pattern = f"%{_escape_like(term)}%"
        conditions.append(
            "(JSON_EXTRACT(a.annot_data, '$.highlighted_text') LIKE ? ESCAPE '\\'"
            " OR JSON_EXTRACT(a.annot_data, '$.notes') LIKE ? ESCAPE '\\')"
        )
        params += [pattern, pattern]

    if book_id is not None:
        conditions.append("a.book = ?")
        params.append(book_id)

    query = f"""
    SELECT a.id, JSON_EXTRACT(a.annot_data, '$.highlighted_text') as highlighted_text,
           JSON_EXTRACT(a.annot_data, '$.notes') as notes,
           JSON_EXTRACT(a.annot_data, '$.spine_index') as spine_index,
           JSON_EXTRACT(a.annot_data, '$.start_cfi') as start_cfi,
           JSON_EXTRACT(a.annot_data, '$.toc_family_titles') as chapter_array,
           a.timestamp, b.id as book_id, b.title as book_title
    FROM annotations a
    JOIN books b ON a.book = b.id
    WHERE {' AND '.join(conditions)}
    ORDER BY a.timestamp DESC, b.title;
    """

    rows = _fetch(query, params)
    state = load_state()

    annotations = []
    for row in rows:
        is_fav, last_read = read_flags(state, row["id"])
        annotations.append(
            {
                "id": row["id"],
                "text": row["highlighted_text"],
                "notes": row["notes"],
                "spine_index": row["spine_index"],
                "start_cfi": row["start_cfi"],
                "timestamp": row["timestamp"],
                "book_id": row["book_id"],
                "book_title": row["book_title"],
                "chapter_name": chapter_array_to_str(row["chapter_array"]),
                "is_favorite": is_fav,
                "last_read": last_read,
            }
        )

    return filter_annotations(annotations, favorite_filter, read_filter)


def filter_annotations(annotations, favorite_filter, read_filter):
    return [
        annotation for annotation in annotations
        if filter_annotation(annotation, favorite_filter, read_filter)
    ]


def filter_annotation(annotation, favorite_filter, read_filter):
    return _matches_filters(
        annotation["is_favorite"], annotation["last_read"], favorite_filter, read_filter
    )


def _matches_filters(is_favorite_value, last_read, favorite_filter, read_filter):
    """The single rule for the favorite and read filters. None means the filter is off."""
    if favorite_filter is not None and bool(is_favorite_value) != favorite_filter:
        return False
    if read_filter is not None and bool(last_read) != read_filter:
        return False
    return True


def _pick_matching_ids(query, params, favorite_filter, read_filter, count):
    """Run a query that returns annotation ids in the order wanted, and keep the
    first `count` ids that pass the filters. Loads the state file once, and stops
    reading candidate rows as soon as enough have matched."""
    state = load_state()
    picked_ids = []

    with closing(get_db_connection()) as conn:
        for row in conn.execute(query, params):
            is_fav, last_read = read_flags(state, row["id"])
            if _matches_filters(is_fav, last_read, favorite_filter, read_filter):
                picked_ids.append(row["id"])
                if len(picked_ids) == count:
                    break
    return picked_ids


def _get_annotations_by_ids(annotation_ids):
    """Load full annotation dicts for the given ids, returned in the same order."""
    if not annotation_ids:
        return []

    placeholders = ",".join("?" for _ in annotation_ids)
    query = f"""
    SELECT a.id, JSON_EXTRACT(a.annot_data, '$.highlighted_text') as highlighted_text,
           JSON_EXTRACT(a.annot_data, '$.notes') as notes,
           JSON_EXTRACT(a.annot_data, '$.spine_index') as spine_index,
           JSON_EXTRACT(a.annot_data, '$.start_cfi') as start_cfi,
           JSON_EXTRACT(a.annot_data, '$.toc_family_titles') as chapter_array,
           a.timestamp, b.title as book_title, b.id as book_id
    FROM annotations a
    JOIN books b ON a.book = b.id
    WHERE a.id IN ({placeholders});
    """

    rows = {row["id"]: row for row in _fetch(query, annotation_ids)}
    state = load_state()

    annotations = []
    for annotation_id in annotation_ids:
        row = rows.get(annotation_id)
        if row is None:  # deleted between the id query and this one
            continue
        is_fav, last_read = read_flags(state, row["id"])
        annotations.append(
            {
                "id": row["id"],
                "text": row["highlighted_text"],
                "notes": row["notes"],
                "spine_index": row["spine_index"],
                "start_cfi": row["start_cfi"],
                "book_title": row["book_title"],
                "book_id": row["book_id"],
                "timestamp": row["timestamp"],
                "chapter_name": chapter_array_to_str(row["chapter_array"]),
                "is_favorite": is_fav,
                "last_read": last_read,
            }
        )
    return annotations
