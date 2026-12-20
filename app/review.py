"""Spaced-repetition rules, kept free of app imports so utils and models can both use them.

Each highlight has a current interval: the wait before it is due again. A mark sets
the next interval with next_interval_days(). Picks are weighted by review_weight().
"""

BASE_INTERVAL_DAYS = 7       # wait after the first read, and the wait after a late read
MAX_INTERVAL_DAYS = 365      # doubling stops here
UNREAD_WEIGHT = 3.0          # never-read highlights count as this overdue
MIN_WEIGHT = 0.05            # recently read highlights stay pickable, just rarely
SECONDS_PER_DAY = 86400


def default_interval_days(reads):
    """Interval for an entry with no stored interval (written before the field existed).
    Assumes the wait doubled once per mark that came before the last one."""
    return min(BASE_INTERVAL_DAYS * 2 ** (max(reads, 1) - 1), MAX_INTERVAL_DAYS)


def next_interval_days(previous_interval, last_read, now):
    """Interval to use after a mark at `now`, given the previous interval and last mark.

    - Never read before: the base interval.
    - Marked before it was due: keep the same interval.
    - Marked on time, or up to one interval late: double it, up to the maximum.
    - Marked more than one interval late: it was forgotten, so start again at base.
    """
    if last_read is None:
        return BASE_INTERVAL_DAYS
    due_at = last_read + previous_interval * SECONDS_PER_DAY
    if now < due_at:
        return previous_interval
    if now - due_at > previous_interval * SECONDS_PER_DAY:
        return BASE_INTERVAL_DAYS
    return min(previous_interval * 2, MAX_INTERVAL_DAYS)


def review_weight(last_read, interval_days, now):
    """Pick weight for one highlight. A weight of 1.0 means due. Unread highlights
    get UNREAD_WEIGHT. A read highlight gets days_since / interval, clamped to
    [MIN_WEIGHT, UNREAD_WEIGHT], so it grows past 1.0 once it is overdue."""
    if last_read is None:
        return UNREAD_WEIGHT
    days_since = max(now - last_read, 0) / SECONDS_PER_DAY
    overdue = days_since / interval_days
    return min(max(overdue, MIN_WEIGHT), UNREAD_WEIGHT)
