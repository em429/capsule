"""Highlights by tag."""
import json
from collections import Counter

from app.models.db import NOT_ARCHIVED, fetch
from app.models.highlights import annotations_by_ids, filter_annotations
from app.models.trash import get_trash_items
from app.utils import all_tags, archived_ids_json, find_tag, fold_text, load_state, read_archived, read_tags


def get_tag_counts():
    """(name, number of highlights) for every tag on a highlight that can be shown."""
    state = load_state()
    rows = fetch(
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


def tagged_ids(state, name):
    key = fold_text(name)
    return [i for i in state if any(fold_text(tag) == key for tag in read_tags(state, i))]


def count_tagged(name):
    """(highlights with the tag, how many of them are archived), to say what renaming or
    deleting it touches. Archived and trashed ones count, since they change too."""
    state = load_state()
    tagged = tagged_ids(state, name)
    rows = fetch(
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
    rows = fetch(
        f"""
        SELECT a.id, a.book
        FROM all_annotations a
        JOIN all_books b ON a.book = b.id
        WHERE a.highlighted_text != ''
          AND a.id IN (SELECT value FROM json_each(?))
          AND {NOT_ARCHIVED}
        ORDER BY b.title, b.id, a.timestamp;
        """,
        (json.dumps(tagged_ids(state, name)), archived_ids_json(state)),
    )
    books = {}
    # A highlight can have a row per Calibre user, so ids are listed once.
    annotations = annotations_by_ids(list(dict.fromkeys(row["id"] for row in rows)))
    for annotation in filter_annotations(annotations, favorite_filter, None):
        book = books.setdefault(
            annotation["book_id"], {"book_title": annotation["book_title"], "annotations": []}
        )
        book["annotations"].append(annotation)
    return find_tag(state, name), books
