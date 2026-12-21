"""Reading days: the calendar and streak on the stats page. No app imports, like review.py."""
from collections import Counter
from datetime import datetime, timedelta

CALENDAR_WEEKS = 26
LEVEL_FLOORS = (1, 2, 5, 10)  # fewest reads in a day for each shade of the calendar


def read_days(state, zone):
    """{date: reads that day} from the state file, with days taken in `zone`."""
    days = Counter()
    for entry in state.values():
        # Highlights not marked since the log began only know their last read.
        times = entry.get("history") or [entry.get("last_read")]
        days.update(datetime.fromtimestamp(t, zone).date() for t in times if t)
    return days


def streak(days, today):
    """Days in a row with a read, up to today. A day without one only ends the streak
    once it is over, so until then it is counted up to yesterday."""
    day = today if days.get(today) else today - timedelta(days=1)
    length = 0
    while days.get(day):
        length += 1
        day -= timedelta(days=1)
    return length


def level(count):
    """Which shade a day with `count` reads gets, 0 for none."""
    return sum(count >= floor for floor in LEVEL_FLOORS)


def calendar_weeks(days, today, weeks=CALENDAR_WEEKS):
    """The last `weeks` weeks, oldest first, each a list of seven days from Monday.
    The days of this week still to come are None."""
    monday = today - timedelta(days=today.weekday())
    first = monday - timedelta(weeks=weeks - 1)

    def cell(day):
        if day > today:
            return None
        count = days.get(day, 0)
        return {"day": day, "count": count, "level": level(count)}

    return [[cell(first + timedelta(days=week * 7 + i)) for i in range(7)] for week in range(weeks)]


def month_labels(weeks):
    """For each week of the calendar, the month that starts in it, or an empty string."""
    return [next((f"{c['day']:%b}" for c in week if c and c["day"].day == 1), "") for week in weeks]
