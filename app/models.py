import calendar
import heapq
import json
import math
import os
import random
import sqlite3
import time
from collections import Counter
from contextlib import closing
from datetime import datetime, timedelta
from itertools import groupby
from pathlib import Path
from zoneinfo import ZoneInfo

from flask import current_app

from app import context, history, related
from app.review import SECONDS_PER_DAY, review_weight
from app import freeform
from app.utils import (
    all_tags,
    archived_ids_json,
    chapter_array_to_str,
    find_tag,
    fold_text,
    load_digests,
    load_state,
    not_resurfaced_ids_json,
    read_archived,
    read_count,
    read_flags,
    read_interval,
    read_tags,
    read_vocabulary,
    update_digests,
    vocabulary_ids,
)


RANDOM_PICK_COUNT = 3
DUE_PAGE_LIMIT = 200  # The due page shows the most overdue this many; the total is reported separately.
RELATED_COUNT = 3     # Related highlights shown under focused view.
RELATED_WORDS = 6     # Shared words named for each, rarest first.
RELATED_COLORS = 7    # As many as `word_colors` in macros.html.

# Archived highlights are hidden everywhere except the archived page. Every query that
# lists or counts highlights ends its WHERE with this and passes archived_ids_json(state).
# It is applied in SQL so that counts, grouping and LIMITs never see archived rows.
NOT_ARCHIVED = "a.id NOT IN (SELECT value FROM json_each(?))"


def _read_only_uri(path):
    # as_uri() escapes characters such as '?' and '#' in the path,
    # which a plain f-string would let break the URI.
    return f"{Path(os.path.abspath(path)).as_uri()}?mode=ro"


def get_db_connection():
    conn = sqlite3.connect(_read_only_uri(current_app.config["DB_PATH"]), uri=True)
    conn.row_factory = sqlite3.Row
    # LIKE and lower() only ignore case for ASCII and never ignore accents.
    conn.create_function("fold", 1, fold_text, deterministic=True)
    _create_views(conn)
    return conn


def _create_views(conn):
    """Every query reads these two temporary views, never the Calibre tables directly.

    A highlight's `id` is Calibre's annot_id (the highlight's uuid), not the row id:
    Calibre deletes and re-inserts a book's rows whenever the viewer saves, so row ids
    change, and anything keyed on them (favorites, read marks) would detach.

    Calibre keeps a row per user, so one id can have several. A deletion leaves a row
    without text, even where another user's copy still has it; those are left out, or a
    lookup by id can land on one."""
    # Calibre stores a comma inside an author's name as '|'.
    books = """
        SELECT id, title, 'book' AS kind,
               (SELECT REPLACE(GROUP_CONCAT(au.name, ' & '), '|', ',')
                FROM main.books_authors_link l
                JOIN main.authors au ON au.id = l.author
                WHERE l.book = bk.id) AS authors
        FROM main.books bk
        """
    # Freeform collections appear as books with negative ids. The file only exists
    # once something has been added to it.
    freeform = current_app.config["FREEFORM_DB"]
    attached = os.path.exists(freeform)
    edits, hidden = False, ""
    if attached:
        conn.execute("ATTACH DATABASE ? AS freeform", (_read_only_uri(freeform),))
        # A file that hasn't been written to since the table was added doesn't have it.
        edits = conn.execute(
            "SELECT 1 FROM freeform.sqlite_master WHERE type = 'table' AND name = 'note_edits'"
        ).fetchone() is not None
        # Calibre highlights in the trash, or deleted from it and not yet from the library.
        if conn.execute(
            "SELECT 1 FROM freeform.sqlite_master WHERE type = 'table' AND name = 'calibre_trash'"
        ).fetchone() is not None:
            hidden = "AND a.annot_id NOT IN (SELECT annot_id FROM freeform.calibre_trash)"

    # A note saved in Capsule stands in for Calibre's, until Calibre's changes to something
    # else. Then Calibre's is shown, and Capsule's is kept beside it as `capsule_note`.
    calibre_note = "JSON_EXTRACT(a.annot_data, '$.notes')"
    notes, capsule_note, join = calibre_note, "NULL", ""
    if edits:
        now = f"trim(coalesce({calibre_note}, ''), ' ' || char(9, 10, 13))"
        unchanged = f"(coalesce({calibre_note}, '') = e.base OR {now} = '')"
        notes = f"iif(e.annot_id IS NOT NULL AND {unchanged}, e.note, {calibre_note})"
        capsule_note = f"iif(NOT {unchanged} AND e.note != '' AND e.note != {now}, e.note, NULL)"
        join = "LEFT JOIN freeform.note_edits e ON e.annot_id = a.annot_id"
    annotations = f"""
        SELECT a.annot_id AS id, a.book, a.format, a.timestamp,
               JSON_EXTRACT(a.annot_data, '$.highlighted_text') AS highlighted_text,
               {notes} AS notes,
               {capsule_note} AS capsule_note,
               {calibre_note} AS calibre_note,
               JSON_EXTRACT(a.annot_data, '$.spine_index') AS spine_index,
               JSON_EXTRACT(a.annot_data, '$.start_cfi') AS start_cfi,
               JSON_EXTRACT(a.annot_data, '$.toc_family_titles') AS chapter_array
        FROM main.annotations a
        {join}
        WHERE JSON_EXTRACT(a.annot_data, '$.highlighted_text') != '' {hidden}
        """

    if attached:
        # A highlight's source takes the chapter's place. A file that hasn't been
        # written to since a column was added doesn't have it yet.
        columns = [row[1] for row in conn.execute("PRAGMA freeform.table_info(highlights)")]
        # The trash is left out, and so is a collection with everything in it.
        live, live_collections = "", ""
        if "deleted_at" in columns:
            live = "WHERE deleted_at IS NULL"
            live_collections = f"WHERE id IN (SELECT collection_id FROM freeform.highlights {live})"
        books += f" UNION ALL SELECT -id, title, kind, NULL FROM freeform.collections {live_collections}"
        source = "iif(source IS NULL, NULL, json_array(source))" if "source" in columns else "NULL"
        annotations += f"""
            UNION ALL
            SELECT id, -collection_id, NULL, timestamp, text, notes, NULL, NULL, NULL, NULL, {source}
            FROM freeform.highlights
            {live}
            """

    conn.execute(f"CREATE TEMP VIEW all_books AS {books}")
    conn.execute(f"CREATE TEMP VIEW all_annotations AS {annotations}")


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
    return _get_annotations_by_ids(
        _weighted_pick_ids(favorite_filter, read_filter, RANDOM_PICK_COUNT, time.time())
    )


def _weighted_pick_ids(favorite_filter, read_filter, count, now):
    """Pick `count` distinct highlights, each chosen with probability proportional
    to its review weight. Uses the exponential-key method (Efraimidis-Spirakis):
    each id gets key = u ** (1 / weight) for a uniform u, and the largest keys win.
    One pass over the candidates, filtered before the pick, with the state loaded once."""
    state = load_state()
    candidates = []
    rows = _fetch(
        f"""
        SELECT a.id
        FROM all_annotations a
        WHERE a.highlighted_text != ''
          AND {NOT_ARCHIVED};
        """,
        (not_resurfaced_ids_json(state),),
    )
    for row in rows:
        annotation_id = row["id"]
        is_fav, last_read = read_flags(state, annotation_id)
        if not _matches_filters(is_fav, last_read, favorite_filter, read_filter):
            continue
        weight = review_weight(last_read, read_interval(state, annotation_id), now)
        candidates.append((annotation_id, weight))
    return _weighted_top(candidates, count)


def _weighted_top(candidates, count):
    """Pick up to `count` ids from (id, weight) pairs, each with probability proportional
    to its weight (Efraimidis-Spirakis keys: u ** (1 / weight), largest keys win)."""
    keyed = [(random.random() ** (1 / weight), annotation_id) for annotation_id, weight in candidates]
    return [annotation_id for _, annotation_id in heapq.nlargest(count, keyed)]


def get_review_info(annotation_id, now=None):
    """Repetition details for one highlight, shown in focused view."""
    now = time.time() if now is None else now
    state = load_state()
    _, last_read = read_flags(state, annotation_id)
    reads = read_count(state, annotation_id)
    interval = read_interval(state, annotation_id)
    weight = review_weight(last_read, interval, now)

    info = {
        "reads": reads,
        "last_read": last_read,
        "weight": weight,
        "due": weight >= 1.0,
        "interval_days": interval,
        "days_until_due": None,
    }
    if last_read is not None:
        due_at = last_read + interval * SECONDS_PER_DAY
        # Negative when overdue: -3 means three days past the due date.
        info["days_until_due"] = math.ceil((due_at - now) / SECONDS_PER_DAY)
    return info


def get_review_stats(now=None):
    """Whole-library numbers for the stats page. Not filtered: it describes the library."""
    now = time.time() if now is None else now
    state = load_state()
    rows = _fetch(
        f"""
        SELECT a.id
        FROM all_annotations a
        WHERE a.highlighted_text != ''
          AND {NOT_ARCHIVED};
        """,
        (not_resurfaced_ids_json(state),),
    )

    buckets = [
        ("Never read", 0),
        ("Under a week", 0),
        ("1 to 4 weeks", 0),
        ("1 to 3 months", 0),
        ("3 to 12 months", 0),
        ("Over a year", 0),
    ]
    stats = {
        "total": 0, "read": 0, "unread": 0, "favorites": 0, "marks": 0,
        "read_last_7_days": 0, "read_last_30_days": 0, "due": 0,
        "unread_weight": 0.0, "total_weight": 0.0,
    }

    for row in rows:
        annotation_id = row["id"]
        is_fav, last_read = read_flags(state, annotation_id)
        reads = read_count(state, annotation_id)
        weight = review_weight(last_read, read_interval(state, annotation_id), now)

        stats["total"] += 1
        stats["favorites"] += is_fav
        stats["marks"] += reads
        stats["total_weight"] += weight
        if weight >= 1.0:
            stats["due"] += 1

        if last_read is None:
            stats["unread"] += 1
            stats["unread_weight"] += weight
            buckets[0] = (buckets[0][0], buckets[0][1] + 1)
            continue

        stats["read"] += 1
        days_since = max(now - last_read, 0) / SECONDS_PER_DAY
        if days_since <= 7:
            stats["read_last_7_days"] += 1
        if days_since <= 30:
            stats["read_last_30_days"] += 1
        index = (
            1 if days_since < 7 else
            2 if days_since < 30 else
            3 if days_since < 90 else
            4 if days_since < 365 else 5
        )
        buckets[index] = (buckets[index][0], buckets[index][1] + 1)

    # Not part of any total above.
    def count(ids):
        return _fetch(
            """
            SELECT COUNT(DISTINCT a.id) AS count
            FROM all_annotations a
            WHERE a.highlighted_text != ''
              AND a.id IN (SELECT value FROM json_each(?));
            """,
            (json.dumps(ids),),
        )[0]["count"]

    words = set(vocabulary_ids(state))
    archived = set(json.loads(archived_ids_json(state)))
    stats["archived"] = count(sorted(archived - words))
    stats["vocabulary"] = count(sorted(words - archived))

    stats["buckets"] = buckets
    stats["unread_share"] = (
        stats["unread_weight"] / stats["total_weight"] if stats["total_weight"] else 0.0
    )
    stats["marks_per_read"] = stats["marks"] / stats["read"] if stats["read"] else 0.0
    return stats


def get_reading_history(now=None):
    """The streak and calendar on the stats page. Read straight from the state file:
    reading an archived highlight, or one since removed from Calibre, still counts."""
    zone = ZoneInfo(current_app.config["DIGEST_TIMEZONE"])
    today = datetime.fromtimestamp(time.time() if now is None else now, zone).date()
    state = load_state()
    words = set(vocabulary_ids(state))
    days = history.read_days({k: v for k, v in state.items() if k not in words}, zone)
    weeks = history.calendar_weeks(days, today)
    shown = [cell for week in weeks for cell in week if cell]
    return {
        "streak": history.streak(days, today),
        "today": days.get(today, 0),
        "weeks": weeks,
        "months": history.month_labels(weeks),
        "read_days": [cell for cell in reversed(shown) if cell["count"]],
    }


def get_book_info():
    """{book id: (title, authors)} for every book and freeform collection."""
    return {row["id"]: (row["title"], row["authors"] or "")
            for row in _fetch("SELECT id, title, authors FROM all_books")}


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
        for row in _fetch(query, (archived_ids_json(load_state()),))
    ]


def get_book_annotations(book_id, favorite_filter=None, read_filter=None):
    query = """
    SELECT a.id, a.highlighted_text,
           a.notes, a.capsule_note,
           a.format, a.spine_index,
           a.start_cfi,
           a.chapter_array,
           a.timestamp, b.title, b.id as book_id
    FROM all_annotations a
    JOIN all_books b ON a.book = b.id
    WHERE a.book = ? AND a.highlighted_text != ''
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
        )

    # Archived rows are dropped here, not in SQL, so a book whose highlights are all
    # archived is an empty page rather than a 404.
    filtered_annotations = filter_annotations(
        [a for a in annotations if not a["is_archived"]], favorite_filter, read_filter
    )

    return {
        "book_title": rows[0]["title"],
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


def get_favorited_annotations():
    query = f"""
    SELECT a.id, a.highlighted_text,
           a.notes, a.capsule_note,
           a.format, a.spine_index,
           a.start_cfi,
           a.chapter_array,
           a.timestamp, b.id as book_id, b.title as book_title, b.kind
    FROM all_annotations a
    JOIN all_books b ON a.book = b.id
    WHERE a.highlighted_text != ''
      AND {NOT_ARCHIVED}
    ORDER BY b.title, a.timestamp;
    """

    state = load_state()
    rows = _fetch(query, (archived_ids_json(state),))

    favorited_annotations = {}

    for row in rows:
        is_fav, last_read = read_flags(state, row["id"])
        if not is_fav:
            continue
        book_id = row["book_id"]
        if book_id not in favorited_annotations:
            favorited_annotations[book_id] = {
                "book_title": row["book_title"],
                "kind": row["kind"],
                "annotations": [],
            }
        favorited_annotations[book_id]["annotations"].append(
            {
                "id": row["id"],
                "book_id": row["book_id"],
                "text": row["highlighted_text"],
                "notes": row["notes"],
                "capsule_note": row["capsule_note"],
                "format": row["format"],
                "spine_index": row["spine_index"],
                "start_cfi": row["start_cfi"],
                "timestamp": row["timestamp"],
                "is_favorite": True,
                "last_read": last_read,
                "is_archived": read_archived(state, row["id"]),
                "tags": read_tags(state, row["id"]),
                "chapter_name": chapter_array_to_str(row["chapter_array"]),
            }
        )

    return favorited_annotations


def _library_highlights(annot_ids):
    """These highlights as they are in the library, whether or not Capsule hides them.
    Ones Calibre no longer has are missing."""
    return _fetch(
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


def get_tag_counts():
    """(name, number of highlights) for every tag on a highlight that can be shown."""
    state = load_state()
    rows = _fetch(
        f"""
        SELECT DISTINCT a.id
        FROM all_annotations a
        JOIN all_books b ON a.book = b.id
        WHERE a.highlighted_text != ''
          AND {NOT_ARCHIVED};
        """,
        (archived_ids_json(state),),
    )
    counts = Counter(fold_text(name) for row in rows for name in read_tags(state, row["id"]))
    return [(name, counts[fold_text(name)]) for name in all_tags(state) if counts[fold_text(name)]]


def _tagged_ids(state, name):
    key = fold_text(name)
    return [i for i in state if any(fold_text(tag) == key for tag in read_tags(state, i))]


def count_tagged(name):
    """(highlights with the tag, how many of them are archived), to say what renaming or
    deleting it touches. Archived and trashed ones count, since they change too."""
    state = load_state()
    tagged = _tagged_ids(state, name)
    rows = _fetch(
        """
        SELECT DISTINCT a.id
        FROM all_annotations a
        WHERE a.highlighted_text != ''
          AND a.id IN (SELECT value FROM json_each(?));
        """,
        (json.dumps(tagged),),
    )
    ids = {row["id"] for row in rows} | ({item["id"] for item in get_trash_items()} & set(tagged))
    return len(ids), sum(read_archived(state, i) for i in ids)


def get_tagged_annotations(name, favorite_filter=None):
    """(tag as written, or None if it isn't in use; its highlights grouped by book)."""
    state = load_state()
    rows = _fetch(
        f"""
        SELECT a.id, a.book
        FROM all_annotations a
        JOIN all_books b ON a.book = b.id
        WHERE a.highlighted_text != ''
          AND a.id IN (SELECT value FROM json_each(?))
          AND {NOT_ARCHIVED}
        ORDER BY b.title, b.id, a.timestamp;
        """,
        (json.dumps(_tagged_ids(state, name)), archived_ids_json(state)),
    )
    books = {}
    # A highlight can have a row per Calibre user, so ids are listed once.
    annotations = _get_annotations_by_ids(list(dict.fromkeys(row["id"] for row in rows)))
    for annotation in filter_annotations(annotations, favorite_filter, None):
        book = books.setdefault(
            annotation["book_id"], {"book_title": annotation["book_title"], "annotations": []}
        )
        book["annotations"].append(annotation)
    return find_tag(state, name), books


def get_archived_annotations():
    """Archived highlights grouped by book. Not filtered, like the favorites page."""
    state = load_state()
    rows = _fetch(
        """
        SELECT a.id, a.highlighted_text,
               a.notes, a.capsule_note,
               a.format, a.spine_index,
               a.start_cfi,
               a.chapter_array,
               a.timestamp, b.id as book_id, b.title as book_title
        FROM all_annotations a
        JOIN all_books b ON a.book = b.id
        WHERE a.highlighted_text != ''
          AND a.id IN (SELECT value FROM json_each(?))
        ORDER BY b.title, a.timestamp;
        """,
        (archived_ids_json(state),),
    )

    archived = {}
    for row in rows:
        is_fav, last_read = read_flags(state, row["id"])
        book = archived.setdefault(row["book_id"], {"book_title": row["book_title"], "annotations": []})
        book["annotations"].append(
            {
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
                "is_archived": True,
                "tags": read_tags(state, row["id"]),
            }
        )
    return archived


def get_freeform_annotations(favorite_filter=None):
    """Freeform highlights grouped by collection."""
    state = load_state()
    rows = _fetch(
        f"""
        SELECT a.id, a.highlighted_text, a.notes, a.capsule_note, a.chapter_array, a.timestamp,
               b.id as book_id, b.title as book_title, b.kind
        FROM all_annotations a
        JOIN all_books b ON a.book = b.id
        WHERE b.id < 0 AND {NOT_ARCHIVED}
        ORDER BY b.kind, b.title, a.timestamp;
        """,
        (archived_ids_json(state),),
    )

    collections = {}
    for row in rows:
        is_fav, last_read = read_flags(state, row["id"])
        if not _matches_filters(is_fav, last_read, favorite_filter, None):
            continue
        collection = collections.setdefault(
            row["book_id"],
            {"book_title": row["book_title"], "kind": row["kind"], "annotations": []},
        )
        collection["annotations"].append(
            {
                "id": row["id"],
                "book_id": row["book_id"],
                "book_title": row["book_title"],
                "text": row["highlighted_text"],
                "notes": row["notes"],
                "capsule_note": row["capsule_note"],
                "format": None,
                "spine_index": None,
                "start_cfi": None,
                "timestamp": row["timestamp"],
                "chapter_name": chapter_array_to_str(row["chapter_array"]),
                "is_favorite": is_fav,
                "last_read": last_read,
                "is_archived": False,
                "tags": read_tags(state, row["id"]),
            }
        )
    return collections


def get_all_annotations(favorite_filter=None):
    query = f"""
    SELECT a.id, a.highlighted_text,
           a.notes, a.capsule_note,
           a.format, a.spine_index,
           a.start_cfi,
           a.chapter_array,
           a.timestamp, b.id as book_id, b.title as book_title
    FROM all_annotations a
    JOIN all_books b ON a.book = b.id
    WHERE a.highlighted_text != ''
      AND {NOT_ARCHIVED}
    ORDER BY a.timestamp DESC, b.title;
    """

    state = load_state()
    rows = _fetch(query, (archived_ids_json(state),))

    annotations = []
    for row in rows:
        is_fav, last_read = read_flags(state, row["id"])
        annotations.append(
            {
                "id": row["id"],
                "text": row["highlighted_text"],
                "notes": row["notes"],
                "capsule_note": row["capsule_note"],
                "format": row["format"],
                "spine_index": row["spine_index"],
                "start_cfi": row["start_cfi"],
                "timestamp": row["timestamp"],
                "book_id": row["book_id"],
                "book_title": row["book_title"],
                "chapter_name": chapter_array_to_str(row["chapter_array"]),
                "is_favorite": is_fav,
                "last_read": last_read,
                "is_archived": read_archived(state, row["id"]),
                "tags": read_tags(state, row["id"]),
            }
        )

    return filter_annotations(annotations, favorite_filter, None)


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
        for row in _fetch(query, (archived_ids_json(load_state()),))
    ]


def get_flashback_annotations(favorite_filter=None, read_filter=None):
    # Try the years in random order and use the first one with a matching highlight,
    # so the section only goes empty when nothing from 1-3 years ago passes the filters.
    years_order = [1, 2, 3]
    random.shuffle(years_order)
    current_date = datetime.now()
    date_range = 10  # Days before and after the target date

    hidden = not_resurfaced_ids_json(load_state())

    for years_ago in years_order:
        target_date = years_before(current_date, years_ago)
        start_date = target_date - timedelta(days=date_range)
        end_date = target_date + timedelta(days=date_range)

        picked_ids = _pick_matching_ids(
            f"""
            SELECT a.id
            FROM all_annotations a
            JOIN all_books b ON a.book = b.id
            WHERE a.highlighted_text != ''
              AND a.timestamp BETWEEN ? AND ?
              AND {NOT_ARCHIVED}
            ORDER BY RANDOM();
            """,
            (start_date.timestamp(), end_date.timestamp(), hidden),
            favorite_filter,
            read_filter,
            1,
        )
        if picked_ids:
            flashback_books = [
                {**annotation, "annotation_id": annotation["id"]}
                for annotation in _get_annotations_by_ids(picked_ids)
            ]
            return {"years_ago": years_ago, "books": flashback_books}

    return {"years_ago": years_order[0], "books": []}


def get_due_annotations(favorite_filter=None, read_filter=None, now=None, limit=DUE_PAGE_LIMIT):
    """Highlights due for review (weight 1.0 or more), most overdue first.
    Returns (total_due, annotations): the total is after filters, and annotations
    holds at most `limit` of them. Due means the same as the stats page's count."""
    due = _due_candidates(favorite_filter, read_filter, time.time() if now is None else now)
    due.sort(key=lambda item: item[1], reverse=True)
    top_ids = [annotation_id for annotation_id, _ in due[:limit]]
    return len(due), _get_annotations_by_ids(top_ids)


def _due_candidates(favorite_filter, read_filter, now):
    """(id, weight) for every highlight that is due and passes the filters."""
    state = load_state()
    rows = _fetch(
        f"""
        SELECT a.id
        FROM all_annotations a
        WHERE a.highlighted_text != ''
          AND {NOT_ARCHIVED};
        """,
        (not_resurfaced_ids_json(state),),
    )

    due = []
    for row in rows:
        annotation_id = row["id"]
        is_fav, last_read = read_flags(state, annotation_id)
        if not _matches_filters(is_fav, last_read, favorite_filter, read_filter):
            continue
        weight = review_weight(last_read, read_interval(state, annotation_id), now)
        if weight >= 1.0:
            due.append((annotation_id, weight))
    return due


def count_due(favorite_filter=None, read_filter=None):
    return len(_due_candidates(favorite_filter, read_filter, time.time()))


def pick_review_ids(favorite_filter, read_filter, count):
    """Up to `count` due highlights for a review session, drawn like random picks. Not
    simply the most overdue: unread highlights all tie, so sessions would walk the
    library in one fixed order."""
    return _weighted_top(_due_candidates(favorite_filter, read_filter, time.time()), count)


def get_review_queue(annotation_ids):
    """The highlights of a review session that still exist, by id. `is_due` turns
    false once one has been marked, so a session never marks it twice."""
    annotations = _get_annotations_by_ids(annotation_ids)
    state = load_state()
    now = time.time()
    for annotation in annotations:
        interval = read_interval(state, annotation["id"])
        annotation["is_due"] = review_weight(annotation["last_read"], interval, now) >= 1.0
    return {annotation["id"]: annotation for annotation in annotations}


DIGEST_PICK_COUNT = 3


def get_digest_annotations(day, create):
    """Highlights in the digest for `day` (YYYY-MM-DD), or None if there is no digest.
    With create=True (today only) a missing digest is picked and stored now."""
    if create:
        ids = get_or_create_digest(day)
    else:
        ids = load_digests().get(day)
        if ids is None:
            return None
    state = load_state()
    return _get_annotations_by_ids([i for i in ids if not read_vocabulary(state, i)])


def get_adjacent_digest_days(day, today):
    """(previous, next) days to link from `day`'s digest, None where there is none.
    Only stored days can be opened, plus today, whose digest is created on request."""
    days = sorted(set(load_digests()) | {today})
    earlier = [d for d in days if d < day]
    later = [d for d in days if day < d <= today]
    return (earlier[-1] if earlier else None, later[0] if later else None)


def get_or_create_digest(day, now=None):
    """Highlight ids for `day`. The first call for a day picks and stores them, so later
    calls return the same three even after marks change the weights. A pick that has
    since been archived or tagged as vocabulary is replaced on the next call, in the same
    position."""
    state = load_state()

    def hidden(annotation_id):
        return read_archived(state, annotation_id) or read_vocabulary(state, annotation_id)

    stored = load_digests().get(day)
    if stored is not None and not any(hidden(i) for i in stored):
        return stored

    now = time.time() if now is None else now
    picks = _pick_for_digest(state, now, exclude=set(stored or ()))
    if not stored and not picks:
        return []

    def change(digests):
        # Read again under the lock: another request may have stored or replaced
        # picks in the meantime, and those must be kept.
        current = digests.get(day)
        if current is None:
            digests[day] = picks[:DIGEST_PICK_COUNT]
        else:
            spare = (i for i in picks if i not in current)
            replaced = (next(spare, None) if hidden(i) else i for i in current)
            digests[day] = [i for i in replaced if i is not None]
        return digests[day]

    return update_digests(change)


def _pick_for_digest(state, now, exclude):
    """Up to DIGEST_PICK_COUNT ids that are not archived, vocabulary or in `exclude`.

    Due highlights come first, weighted as in random picks. Unread highlights count as
    due (weight 3.0). If fewer than three are due, the rest come from the not-yet-due
    read highlights, also weighted."""
    due, not_due = [], []
    for row in _fetch(
        f"""
        SELECT a.id
        FROM all_annotations a
        WHERE a.highlighted_text != ''
          AND {NOT_ARCHIVED};
        """,
        (not_resurfaced_ids_json(state),),
    ):
        annotation_id = row["id"]
        if annotation_id in exclude:
            continue
        _, last_read = read_flags(state, annotation_id)
        weight = review_weight(last_read, read_interval(state, annotation_id), now)
        (due if weight >= 1.0 else not_due).append((annotation_id, weight))

    ids = _weighted_top(due, DIGEST_PICK_COUNT)
    if len(ids) < DIGEST_PICK_COUNT:
        ids += _weighted_top(not_due, DIGEST_PICK_COUNT - len(ids))
    return ids


def get_highlights_with_notes(favorite_filter=None, read_filter=None):
    query = f"""
    SELECT a.id, a.highlighted_text,
           a.notes, a.capsule_note,
           a.format, a.spine_index,
           a.start_cfi,
           a.chapter_array,
           a.timestamp, b.id as book_id, b.title as book_title
    FROM all_annotations a
    JOIN all_books b ON a.book = b.id
    WHERE a.highlighted_text != ''
      AND a.notes != ''
      AND {NOT_ARCHIVED}
    ORDER BY b.title, a.timestamp;
    """

    state = load_state()
    rows = _fetch(query, (archived_ids_json(state),))

    highlights_with_notes = {}

    for row in rows:
        is_fav, last_read = read_flags(state, row["id"])
        annotation = {
            "id": row["id"],
            "book_id": row["book_id"],
            "text": row["highlighted_text"],
            "notes": row["notes"],
            "capsule_note": row["capsule_note"],
            "format": row["format"],
            "spine_index": row["spine_index"],
            "start_cfi": row["start_cfi"],
            "timestamp": row["timestamp"],
            "is_favorite": is_fav,
            "last_read": last_read,
            "is_archived": read_archived(state, row["id"]),
            "tags": read_tags(state, row["id"]),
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


def search_annotations(term="", book_id=None, favorite_filter=None, read_filter=None,
                       match_authors=False):
    """Newest-first highlights whose text or notes contain `term` (ignoring case and accents),
    limited to `book_id` when given. With match_authors, highlights from books whose
    author name contains `term` match too. An empty term matches every highlight, so
    a book alone can be browsed."""
    term = term.strip()
    conditions = ["a.highlighted_text != ''"]
    params = []

    if term:
        columns = ["a.highlighted_text", "a.notes", "a.capsule_note"]
        if match_authors:
            columns.append("b.authors")
        matches = [f"instr(fold({column}), ?) > 0" for column in columns]
        params += [fold_text(term)] * len(columns)
        conditions.append(f"({' OR '.join(matches)})")

    if book_id is not None:
        conditions.append("a.book = ?")
        params.append(book_id)

    state = load_state()
    conditions.append(NOT_ARCHIVED)
    params.append(archived_ids_json(state))

    query = f"""
    SELECT a.id, a.highlighted_text,
           a.notes, a.capsule_note,
           a.format, a.spine_index,
           a.start_cfi,
           a.chapter_array,
           a.timestamp, b.id as book_id, b.title as book_title
    FROM all_annotations a
    JOIN all_books b ON a.book = b.id
    WHERE {' AND '.join(conditions)}
    ORDER BY a.timestamp DESC, b.title;
    """

    rows = _fetch(query, params)

    annotations = []
    for row in rows:
        is_fav, last_read = read_flags(state, row["id"])
        annotations.append(
            {
                "id": row["id"],
                "text": row["highlighted_text"],
                "notes": row["notes"],
                "capsule_note": row["capsule_note"],
                "format": row["format"],
                "spine_index": row["spine_index"],
                "start_cfi": row["start_cfi"],
                "timestamp": row["timestamp"],
                "book_id": row["book_id"],
                "book_title": row["book_title"],
                "chapter_name": chapter_array_to_str(row["chapter_array"]),
                "is_favorite": is_fav,
                "last_read": last_read,
                "is_archived": read_archived(state, row["id"]),
                "tags": read_tags(state, row["id"]),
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


def get_highlight_source(annotation_id):
    """One highlight by id, or None, with its format for finding it in the book's text.
    The filters don't apply and archived highlights are included: this is only asked
    for one the user tapped."""
    rows = _fetch(
        """
        SELECT a.id, a.highlighted_text, a.notes, a.capsule_note, a.calibre_note, a.format, a.spine_index, a.start_cfi,
               a.chapter_array, a.timestamp, b.id AS book_id, b.title AS book_title
        FROM all_annotations a
        JOIN all_books b ON a.book = b.id
        WHERE a.id = ? AND a.highlighted_text != '';
        """,
        (annotation_id,),
    )
    if not rows:
        return None
    row = rows[0]
    state = load_state()
    is_fav, last_read = read_flags(state, row["id"])
    return {
        "is_archived": read_archived(state, row["id"]),
        "tags": read_tags(state, row["id"]),
        "id": row["id"],
        "text": row["highlighted_text"],
        "notes": row["notes"],
        "capsule_note": row["capsule_note"],
        "calibre_note": row["calibre_note"],
        "timestamp": row["timestamp"],
        "format": row["format"],
        "spine_index": row["spine_index"],
        "start_cfi": row["start_cfi"],
        "chapter_name": chapter_array_to_str(row["chapter_array"]),
        "book_id": row["book_id"],
        "book_title": row["book_title"],
        "is_favorite": is_fav,
        "last_read": last_read,
    }


def get_saved_place(book_id):
    """The highlight of this book that focused view last stepped to, or None. Looked up
    across the whole book: the filters or the archive may have hidden it since."""
    state = load_state()
    rows = _fetch(
        "SELECT a.id FROM all_annotations a WHERE a.book = ? AND a.highlighted_text != '';",
        (book_id,),
    )
    places = [
        (state[row["id"]]["place"], row["id"]) for row in rows if "place" in state.get(row["id"], {})
    ]
    return get_highlight_source(max(places)[1]) if places else None


def _get_annotations_by_ids(annotation_ids):
    """Load full annotation dicts for the given ids, returned in the same order."""
    if not annotation_ids:
        return []

    placeholders = ",".join("?" for _ in annotation_ids)
    query = f"""
    SELECT a.id, a.highlighted_text,
           a.notes, a.capsule_note,
           a.format, a.spine_index,
           a.start_cfi,
           a.chapter_array,
           a.timestamp, b.title as book_title, b.id as book_id
    FROM all_annotations a
    JOIN all_books b ON a.book = b.id
    WHERE a.id IN ({placeholders});
    """

    rows = {row["id"]: row for row in _fetch(query, annotation_ids)}
    state = load_state()

    annotations = []
    for annotation_id in annotation_ids:
        row = rows.get(annotation_id)
        # Missing: deleted from Calibre. Archived: a stored digest can name highlights
        # that were archived after it was picked.
        if row is None or read_archived(state, annotation_id):
            continue
        is_fav, last_read = read_flags(state, row["id"])
        annotations.append(
            {
                "id": row["id"],
                "text": row["highlighted_text"],
                "notes": row["notes"],
                "capsule_note": row["capsule_note"],
                "format": row["format"],
                "spine_index": row["spine_index"],
                "start_cfi": row["start_cfi"],
                "book_title": row["book_title"],
                "book_id": row["book_id"],
                "timestamp": row["timestamp"],
                "chapter_name": chapter_array_to_str(row["chapter_array"]),
                "is_favorite": is_fav,
                "last_read": last_read,
                "is_archived": read_archived(state, row["id"]),
                "tags": read_tags(state, row["id"]),
            }
        )
    return annotations


# The word index behind related highlights, with the versions of the files it was built from.
# Splitting every highlight into words is too slow to repeat on each page view.
_related_cache = (None, None)


def _file_version(path):
    try:
        stat = os.stat(path)
    except FileNotFoundError:
        return (path, None)
    return (path, stat.st_mtime_ns, stat.st_size)


def _related_index():
    global _related_cache
    # Taken before reading, so a change made meanwhile is picked up next time.
    version = tuple(_file_version(current_app.config[name]) for name in ("DB_PATH", "FREEFORM_DB"))
    cached_version, index = _related_cache
    if version != cached_version:
        rows = _fetch(
            """
            SELECT a.id, a.book, a.highlighted_text
            FROM all_annotations a
            JOIN all_books b ON a.book = b.id
            WHERE a.highlighted_text != '';
            """
        )
        index = related.build_index(tuple(row) for row in rows)
        _related_cache = (version, index)
    return index


def get_related_annotations(annotation_id, favorite_filter=None):
    """Up to RELATED_COUNT highlights from other books that share unusual words with this
    one, the most related first and at most one per book. Each has `shared_words`,
    `text_parts` (see related.mark) and `word_colors` (see related.color_words)."""
    index = _related_index()
    state = load_state()
    shared_words, books, passages = {}, set(), set()
    for other, shared in related.rank(index, annotation_id):
        book_id = index.book_of[other]
        passage = index.passage_of[other]
        if book_id in books or passage in passages:
            continue
        if read_archived(state, other) or read_vocabulary(state, other):
            continue
        if not _matches_filters(*read_flags(state, other), favorite_filter, None):
            continue
        books.add(book_id)
        passages.add(passage)
        shared_words[other] = shared[:RELATED_WORDS]
        if len(shared_words) == RELATED_COUNT:
            break

    colors = related.color_words(list(shared_words.values()), RELATED_COLORS)
    return [
        {
            **annotation,
            "shared_words": shared_words[annotation["id"]],
            "text_parts": related.mark(annotation["text"], shared_words[annotation["id"]]),
            "word_colors": colors,
        }
        for annotation in _get_annotations_by_ids(list(shared_words))
    ]


def _context_db():
    """A read-only connection to the extracted book text, or None if there is none."""
    path = current_app.config["CONTEXT_DB"]
    if not os.path.exists(path):
        return None
    return sqlite3.connect(_read_only_uri(path), uri=True)


def get_context_books():
    """Ids of the books whose text has been extracted."""
    conn = _context_db()
    if conn is None:
        return frozenset()
    with closing(conn):
        return frozenset(book_id for book_id, _ in context.stored_books(conn))


def get_book_sections(book_id, fmt):
    conn = _context_db()
    if conn is None:
        return []
    with closing(conn):
        return context.load_sections(conn, book_id, fmt)
