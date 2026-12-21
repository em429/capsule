import json
import re
import unittest
from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from app import app, history
from app.utils import toggle_archived, undo_last_read, update_last_read
from tests.test_app import FAVORITE_ID, NOTE_ID, CapsuleTestCase

PARIS = ZoneInfo("Europe/Paris")
TODAY = date(2026, 3, 18)  # a Wednesday


def at(day, hour=12):
    return datetime(day.year, day.month, day.day, hour, tzinfo=PARIS).timestamp()


def ago(days):
    return TODAY - timedelta(days=days)


class TestReadDays(unittest.TestCase):
    def test_counts_every_logged_read_on_its_day(self):
        state = {
            "a": {"history": [at(ago(2)), at(ago(1)), at(ago(1), 18)], "last_read": at(ago(1), 18)},
            "b": {"history": [at(ago(1))], "last_read": at(ago(1))},
        }
        self.assertEqual(history.read_days(state, PARIS), {ago(2): 1, ago(1): 3})

    def test_an_entry_from_before_the_log_counts_its_last_read(self):
        state = {"a": {"last_read": at(ago(5))}, "b": {"favorite": True, "last_read": None}}
        self.assertEqual(history.read_days(state, PARIS), {ago(5): 1})

    def test_the_day_is_the_one_in_the_given_time_zone(self):
        late = datetime(2026, 3, 17, 23, 30, tzinfo=timezone.utc).timestamp()
        self.assertEqual(history.read_days({"a": {"history": [late]}}, PARIS), {date(2026, 3, 18): 1})


class TestStreak(unittest.TestCase):
    def test_counts_the_days_in_a_row_up_to_today(self):
        days = {ago(0): 1, ago(1): 4, ago(2): 1, ago(4): 1}
        self.assertEqual(history.streak(days, TODAY), 3)

    def test_is_not_broken_until_today_is_over(self):
        self.assertEqual(history.streak({ago(1): 1, ago(2): 1}, TODAY), 2)

    def test_a_missed_day_ends_it(self):
        self.assertEqual(history.streak({ago(2): 1, ago(3): 1}, TODAY), 0)
        self.assertEqual(history.streak({}, TODAY), 0)


class TestCalendar(unittest.TestCase):
    def test_weeks_run_monday_to_sunday_and_end_with_this_one(self):
        weeks = history.calendar_weeks({}, TODAY, 26)
        self.assertEqual(len(weeks), 26)
        self.assertTrue(all(len(week) == 7 for week in weeks))
        self.assertEqual(weeks[0][0]["day"], date(2026, 3, 16) - timedelta(weeks=25))
        # Today is Wednesday; the rest of the week hasn't happened.
        self.assertEqual([cell and cell["day"] for cell in weeks[-1]],
                         [date(2026, 3, 16), date(2026, 3, 17), TODAY, None, None, None, None])

    def test_more_reads_make_a_darker_day(self):
        levels = [history.level(count) for count in (0, 1, 2, 4, 5, 9, 10, 300)]
        self.assertEqual(levels, [0, 1, 2, 2, 3, 3, 4, 4])

    def test_months_are_named_over_the_week_they_start_in(self):
        months = history.month_labels(history.calendar_weeks({}, TODAY, 8))
        # The eight weeks start on 26 January; 1 February and 1 March fall in the first and fifth.
        self.assertEqual(months, ["Feb", "", "", "", "Mar", "", "", ""])


class TestStatsHistory(CapsuleTestCase):
    def stats(self):
        response = self.client.get("/stats")
        self.assertEqual(response.status_code, 200)
        return response.get_data(as_text=True)

    def streak(self, html):
        return re.search(r'id="streak">([^<]*)<', html).group(1)

    def today_cell(self, html):
        today = datetime.now(PARIS).date()
        return re.search(rf'data-day="{today.isoformat()}"\s+data-level="(\d)"\s+title="([^"]*)"', html).groups()

    def test_nothing_read_yet(self):
        html = self.stats()
        self.assertEqual(self.streak(html), "0 days")
        self.assertEqual(self.today_cell(html)[0], "0")
        self.assertEqual(html.count("data-day="), len(set(re.findall(r'data-day="([^"]*)"', html))))

    def test_reads_today_start_a_streak_and_fill_the_day(self):
        with app.app_context():
            update_last_read(NOTE_ID)
            update_last_read(FAVORITE_ID)
        html = self.stats()
        self.assertEqual(self.streak(html), "1 day")
        level, title = self.today_cell(html)
        self.assertEqual(level, "2")
        self.assertTrue(title.endswith(": 2 read"), title)

    def test_the_log_counts_earlier_days(self):
        now = datetime.now(PARIS).replace(hour=12)
        times = [(now - timedelta(days=days)).timestamp() for days in (2, 1, 0)]
        with open(self.state_path, "w") as f:
            json.dump({NOTE_ID: {"history": times, "last_read": times[-1]}}, f)
        self.assertEqual(self.streak(self.stats()), "3 days")

    def test_reading_an_archived_highlight_still_counts_and_undo_takes_it_back(self):
        with app.app_context():
            marked_at = update_last_read(NOTE_ID)
            toggle_archived(NOTE_ID)
        self.assertEqual(self.streak(self.stats()), "1 day")
        with app.app_context():
            undo_last_read(NOTE_ID, marked_at)
        self.assertEqual(self.streak(self.stats()), "0 days")


if __name__ == "__main__":
    unittest.main()
