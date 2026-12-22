"""The numbers and reading history on the stats page."""
import json
import time
from datetime import datetime
from zoneinfo import ZoneInfo

from flask import current_app

from app import history
from app.models.db import NOT_ARCHIVED, fetch
from app.review import SECONDS_PER_DAY, review_weight
from app.utils import (
    archived_ids_json,
    load_state,
    not_resurfaced_ids_json,
    read_count,
    read_flags,
    read_interval,
    vocabulary_ids,
)


def get_review_stats(now=None):
    """Whole-library numbers for the stats page. Not filtered: it describes the library."""
    now = time.time() if now is None else now
    state = load_state()
    rows = fetch(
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
        return fetch(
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
