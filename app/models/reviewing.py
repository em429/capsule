"""Picking highlights to show: random picks, flashbacks, what is due and review sessions."""
import calendar
import hashlib
import heapq
import json
import math
import random
import time
from datetime import datetime, timedelta

from app.models.db import NOT_ARCHIVED, fetch
from app.models.highlights import annotations_by_ids, matches_filters, pick_matching_ids
from app.models.tags import tagged_ids
from app.review import SECONDS_PER_DAY, review_weight
from app.utils import (
    archived_ids_json,
    load_state,
    not_resurfaced_ids_json,
    read_count,
    read_flags,
    read_interval,
    read_setting,
    read_vocabulary,
)


DUE_PAGE_LIMIT = 200  # The due page shows the most overdue this many; the total is reported separately.


def years_before(moment, years):
    """Return the same calendar date `years` years earlier.

    Feb 29 maps to Feb 28 when the target year is not a leap year.
    """
    year = moment.year - years
    day = min(moment.day, calendar.monthrange(year, moment.month)[1])
    return moment.replace(year=year, day=day)


def get_random_annotations(favorite_filter=None, read_filter=None):
    return annotations_by_ids(
        _weighted_pick_ids(favorite_filter, read_filter, read_setting("front_page_count"), time.time())
    )


def _weighted_pick_ids(favorite_filter, read_filter, count, now):
    """Pick `count` distinct highlights, each chosen with probability proportional
    to its review weight. Uses the exponential-key method (Efraimidis-Spirakis):
    each id gets key = u ** (1 / weight) for a uniform u, and the largest keys win.
    One pass over the candidates, filtered before the pick, with the state loaded once."""
    state = load_state()
    candidates = []
    rows = fetch(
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
        if not matches_filters(is_fav, last_read, favorite_filter, read_filter):
            continue
        weight = review_weight(last_read, read_interval(state, annotation_id), now)
        candidates.append((annotation_id, weight))
    return weighted_top(candidates, count)


def weighted_top(candidates, count):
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

        picked_ids = pick_matching_ids(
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
                for annotation in annotations_by_ids(picked_ids)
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
    return len(due), annotations_by_ids(top_ids)


def _reviewable_ids(state, book_id=None, tag=None):
    """The ids a review draws from: everything that is resurfaced, or one book or tag.

    A tag gives what its page lists, so the vocabulary tag can be reviewed. A book
    leaves vocabulary words out, unless it has nothing else."""
    where, params, hidden = "", (), not_resurfaced_ids_json
    if tag is not None:
        where, params = "AND a.id IN (SELECT value FROM json_each(?))", (json.dumps(tagged_ids(state, tag)),)
        hidden = archived_ids_json
    elif book_id is not None:
        where, params = "AND a.book = ?", (book_id,)
        hidden = archived_ids_json
    rows = fetch(
        f"""
        SELECT a.id
        FROM all_annotations a
        WHERE a.highlighted_text != ''
          {where}
          AND {NOT_ARCHIVED};
        """,
        (*params, hidden(state)),
    )
    ids = [row["id"] for row in rows]
    if tag is None and book_id is None:
        return ids
    ids = list(dict.fromkeys(ids))  # a highlight can have a row per Calibre user
    if book_id is None:
        return ids
    return [i for i in ids if not read_vocabulary(state, i)] or ids


def _due_candidates(favorite_filter, read_filter, now, **scope):
    """(id, weight) for every highlight in the scope that is due and passes the filters."""
    state = load_state()
    due = []
    for annotation_id in _reviewable_ids(state, **scope):
        is_fav, last_read = read_flags(state, annotation_id)
        if not matches_filters(is_fav, last_read, favorite_filter, read_filter):
            continue
        weight = review_weight(last_read, read_interval(state, annotation_id), now)
        if weight >= 1.0:
            due.append((annotation_id, weight))
    return due


def count_due(favorite_filter=None, read_filter=None, **scope):
    return len(_due_candidates(favorite_filter, read_filter, time.time(), **scope))


def count_reviewable(favorite_filter, **scope):
    """(highlights a review of this book or tag can show, how many of them are due)."""
    state = load_state()
    total = sum(
        matches_filters(*read_flags(state, i), favorite_filter, None)
        for i in _reviewable_ids(state, **scope)
    )
    return total, count_due(favorite_filter, **scope)


def get_review_walk(favorite_filter, seed, since, **scope):
    """A "review all" session: (ids in order, the sort key, how many were marked in it).

    Too long to list in the address, so the order is worked out again on every step
    from `seed` and `since`, the time it began. Those due at that time come first,
    shuffled. Marking one doesn't move it, and the key places any id, so a step still
    leads on after a highlight has left the list."""
    state = load_state()

    def marked(annotation_id):
        last_read = read_flags(state, annotation_id)[1]
        return last_read is not None and last_read >= since

    def key(annotation_id):
        last_read = read_flags(state, annotation_id)[1]
        was_due = marked(annotation_id) or review_weight(
            last_read, read_interval(state, annotation_id), since
        ) >= 1.0
        return (not was_due, hashlib.sha256(f"{seed}:{annotation_id}".encode()).digest())

    ids = sorted(
        (i for i in _reviewable_ids(state, **scope)
         if matches_filters(*read_flags(state, i), favorite_filter, None)),
        key=key,
    )
    return ids, key, sum(map(marked, ids))


def pick_review_ids(favorite_filter, read_filter, count, **scope):
    """Up to `count` due highlights for a review session, drawn like random picks. Not
    simply the most overdue: unread highlights all tie, so sessions would walk the
    library in one fixed order."""
    return weighted_top(_due_candidates(favorite_filter, read_filter, time.time(), **scope), count)


def get_review_queue(annotation_ids):
    """The highlights of a review session that still exist, by id. `is_due` turns
    false once one has been marked, so a session never marks it twice."""
    annotations = annotations_by_ids(annotation_ids)
    state = load_state()
    now = time.time()
    for annotation in annotations:
        interval = read_interval(state, annotation["id"])
        annotation["is_due"] = review_weight(annotation["last_read"], interval, now) >= 1.0
    return {annotation["id"]: annotation for annotation in annotations}
