"""Marking as read, undoing it, and how times are shown."""
import json
import time
import unittest
from datetime import datetime
from unittest import mock

from app import app
from app.models.reviewing import years_before
from app.utils import exact_time, load_state, time_ago, to_datetime
from tests.helpers import BOOK_ONE, BOOK_TWO, CapsuleTestCase, FAVORITE_ID, NOTE_ID, shown_date


class TestUndoRead(CapsuleTestCase):
    def write_state(self, state):
        with open(self.state_path, "w") as f:
            json.dump(state, f)

    def entry(self):
        with app.app_context():
            return load_state()[FAVORITE_ID]

    def mark(self):
        response = self.client.post(f"/update_last_read/{FAVORITE_ID}", headers=self.csrf_headers())
        return response.get_json()["new_timestamp"]

    def undo(self, marked_at, annotation_id=FAVORITE_ID):
        return self.client.post(
            f"/undo_last_read/{annotation_id}", data={"marked_at": marked_at},
            headers=self.csrf_headers(),
        )

    def test_undoing_the_first_mark_leaves_the_highlight_unread(self):
        response = self.undo(self.mark())

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.get_json(), {"success": True, "last_read": None, "display": None, "title": None})
        self.assertEqual(self.entry(), {"favorite": False, "last_read": None, "history": []})

    def test_undo_restores_the_earlier_time_count_and_interval(self):
        before = {"favorite": True, "archived": False, "last_read": time.time() - 8 * 86400,
                  "read_count": 3, "interval_days": 7}
        self.write_state({FAVORITE_ID: dict(before)})
        marked_at = self.mark()
        self.assertEqual(self.entry()["interval_days"], 14)

        response = self.undo(marked_at)

        self.assertEqual(response.get_json()["last_read"], before["last_read"])
        self.assertEqual(response.get_json()["display"], "1 week ago")
        self.assertEqual(response.get_json()["title"], shown_date(before["last_read"], "%Y-%m-%d %H:%M"))
        # The old read time stays in the history: that reading did happen.
        self.assertEqual(self.entry(), {**before, "history": [before["last_read"]]})

    def test_a_mark_can_only_be_undone_once(self):
        marked_at = self.mark()
        self.undo(marked_at)
        self.assertEqual(self.undo(marked_at).status_code, 409)

    def test_undo_of_a_mark_that_is_no_longer_the_latest_changes_nothing(self):
        first = self.mark()
        self.mark()
        entry = self.entry()

        self.assertEqual(self.undo(first).status_code, 409)
        self.assertEqual(self.entry(), entry)

    def test_undo_rejects_bad_requests(self):
        marked_at = self.mark()
        self.assertEqual(self.undo("soon").status_code, 400)
        self.assertEqual(self.undo(marked_at, annotation_id="hl-unknown").status_code, 409)
        self.assertEqual(
            self.client.post(f"/undo_last_read/{FAVORITE_ID}", data={"marked_at": marked_at}).status_code, 403
        )
        with app.app_context():
            self.assertNotIn("hl-unknown", load_state())

    def test_every_mark_is_logged(self):
        first, second = self.mark(), self.mark()
        self.assertEqual(self.entry()["history"], [first, second])

    def test_the_log_starts_with_the_read_time_known_before_it_existed(self):
        self.write_state({FAVORITE_ID: {"favorite": False, "last_read": 1000.0}})
        marked_at = self.mark()
        self.assertEqual(self.entry()["history"], [1000.0, marked_at])


class TestDates(unittest.TestCase):
    def test_dates_are_shown_in_the_digest_time_zone(self):
        # 2023-11-14 22:13:20 UTC: already the next day fourteen hours east.
        with mock.patch.dict(app.config, DIGEST_TIMEZONE="Pacific/Kiritimati"), app.app_context():
            self.assertEqual(to_datetime(1_700_000_000), "2023-11-15 12:13:20")
            self.assertEqual(exact_time(1_700_000_000), "2023-11-15 12:13")

    def test_years_before_plain_date(self):
        self.assertEqual(years_before(datetime(2026, 12, 20), 1), datetime(2025, 12, 20))

    def test_years_before_leap_day_to_non_leap_year(self):
        self.assertEqual(years_before(datetime(2028, 2, 29), 1), datetime(2027, 2, 28))

    def test_years_before_leap_day_to_leap_year(self):
        self.assertEqual(years_before(datetime(2028, 2, 29), 4), datetime(2024, 2, 29))


class TestTimeAgo(unittest.TestCase):
    def test_rounds_down_to_the_largest_whole_unit(self):
        now, minute, hour, day = 1_800_000_000.0, 60, 3600, 86400
        cases = [
            (0, "just now"), (59, "just now"),
            (minute, "1 minute ago"), (hour - 1, "59 minutes ago"),
            (hour, "1 hour ago"), (day - 1, "23 hours ago"),
            (day, "1 day ago"), (7 * day - 1, "6 days ago"),
            (7 * day, "1 week ago"), (21 * day, "3 weeks ago"), (30 * day - 1, "4 weeks ago"),
            (30 * day, "1 month ago"), (364 * day, "11 months ago"),
            (365 * day, "1 year ago"), (800 * day, "2 years ago"),
        ]
        for seconds, words in cases:
            self.assertEqual(time_ago(now - seconds, now=now), words, seconds)

    def test_a_time_slightly_in_the_future_is_just_now(self):
        self.assertEqual(time_ago(1_800_000_030.0, now=1_800_000_000.0), "just now")


class TestReadTimeOnPages(CapsuleTestCase):
    def setUp(self):
        super().setUp()
        self.read_at = time.time() - 22 * 86400
        with open(self.state_path, "w") as f:
            json.dump({NOTE_ID: {"favorite": False, "last_read": self.read_at}}, f)

    def test_card_says_how_long_ago_and_keeps_the_date_for_hovering(self):
        page = self.client.get(f"/book/{BOOK_TWO}").get_data(as_text=True)
        self.assertIn('<span class="last-read">3 weeks ago</span>', page)
        self.assertIn(f'title="{shown_date(self.read_at, "%Y-%m-%d %H:%M")}"', page)
        self.assertNotIn(shown_date(self.read_at), page)

    def test_unread_card_has_no_date_to_hover(self):
        page = self.client.get(f"/book/{BOOK_ONE}").get_data(as_text=True)
        self.assertIn("mark as read", page)
        self.assertNotRegex(page, r'class="[^"]*last-read-btn[^>]*title=')

    def test_focused_view_says_how_long_ago(self):
        page = self.client.get(f"/focus/{NOTE_ID}?book_id={BOOK_TWO}", follow_redirects=True).get_data(as_text=True)
        self.assertIn("Last read 3 weeks ago.", " ".join(page.split()))


if __name__ == "__main__":
    unittest.main()
