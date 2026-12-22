"""The daily digest."""
import hashlib
import time
from datetime import date, datetime
from zoneinfo import ZoneInfo

from flask import current_app

from app.models.db import NOT_ARCHIVED, fetch
from app.models.highlights import annotations_by_ids
from app.models.reviewing import weighted_top, years_before
from app.review import review_weight
from app.utils import (
    load_digests,
    load_state,
    not_resurfaced_ids_json,
    read_archived,
    read_flags,
    read_interval,
    read_setting,
    read_vocabulary,
    update_digests,
)


# How far from the date a highlight under the digest may be, so that it is "this week".
FLASHBACK_DAYS = 3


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
    return annotations_by_ids([i for i in ids if not read_vocabulary(state, i)])


def get_digest_flashback(day, exclude):
    """A highlight from an earlier year to go under `day`'s digest, or None. `exclude` are
    the ids already in that digest.

    One saved within FLASHBACK_DAYS of `day`'s date comes first; without any, one saved at
    least a year before. It gets `years_ago` and `same_week`. Nothing is stored: the date
    and the id decide which candidate wins, so the page and the Shortcut agree all day,
    and archiving it brings up another."""
    zone = ZoneInfo(current_app.config["DIGEST_TIMEZONE"])
    today = date.fromisoformat(day)
    state = load_state()
    same_week, older = {}, {}  # id -> how many years ago
    for row in fetch(
        f"""
        SELECT a.id, a.timestamp
        FROM all_annotations a
        JOIN all_books b ON a.book = b.id
        WHERE a.highlighted_text != ''
          AND {NOT_ARCHIVED};
        """,
        (not_resurfaced_ids_json(state),),
    ):
        if row["id"] in exclude:
            continue
        saved = datetime.fromtimestamp(row["timestamp"], zone).date()
        # The nearest anniversary, which may fall on the other side of a new year.
        nearest = round((today - saved).days / 365.25)
        if nearest >= 1 and abs((saved - years_before(today, nearest)).days) <= FLASHBACK_DAYS:
            same_week[row["id"]] = nearest
            continue
        whole = today.year - saved.year
        if saved > years_before(today, whole):
            whole -= 1
        if whole >= 1:
            older[row["id"]] = whole

    candidates = same_week or older
    if not candidates:
        return None
    picked = min(candidates, key=lambda i: hashlib.sha256(f"{day}:{i}".encode()).digest())
    return {
        **annotations_by_ids([picked])[0],
        "years_ago": candidates[picked],
        "same_week": bool(same_week),
    }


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
    count = read_setting("digest_count")
    picks = _pick_for_digest(state, now, count, exclude=set(stored or ()))
    if not stored and not picks:
        return []

    def change(digests):
        # Read again under the lock: another request may have stored or replaced
        # picks in the meantime, and those must be kept.
        current = digests.get(day)
        if current is None:
            digests[day] = picks[:count]
        else:
            spare = (i for i in picks if i not in current)
            replaced = (next(spare, None) if hidden(i) else i for i in current)
            digests[day] = [i for i in replaced if i is not None]
        return digests[day]

    return update_digests(change)


def _pick_for_digest(state, now, count, exclude):
    """Up to `count` ids that are not archived, vocabulary or in `exclude`.

    Due highlights come first, weighted as in random picks. Unread highlights count as
    due (weight 3.0). If fewer than `count` are due, the rest come from the not-yet-due
    read highlights, also weighted."""
    due, not_due = [], []
    for row in fetch(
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

    ids = weighted_top(due, count)
    if len(ids) < count:
        ids += weighted_top(not_due, count - len(ids))
    return ids
