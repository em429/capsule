"""Spaced repetition: intervals, weights and what is due."""
import unittest
import json
import random
import time
from datetime import datetime

from app import app
from app.models.reviewing import _weighted_pick_ids
from app.models.stats import get_review_stats
from app.review import review_weight
from app.review import (
    MAX_INTERVAL_DAYS,
    MIN_WEIGHT,
    UNREAD_WEIGHT,
    default_interval_days,
    next_interval_days,
)
from app.utils import load_state, read_count
from tests.helpers import (
    BOOK_TWO,
    CapsuleTestCase,
    EMPTY_TEXT_ID,
    FAVORITE_ID,
    FLASHBACK_IDS,
    NOTE_ID,
    THIRD_BOOK_ID,
)


DAY = 86400
NOW = 1_800_000_000.0  # fixed clock for the review tests


class TestReview(CapsuleTestCase):
    def write_state(self, state):
        with open(self.state_path, "w") as f:
            json.dump(state, f)

    def test_default_interval_for_entries_without_one(self):
        self.assertEqual(default_interval_days(1), 7)
        self.assertEqual(default_interval_days(2), 14)
        self.assertEqual(default_interval_days(50), MAX_INTERVAL_DAYS)

    def test_first_read_sets_base_interval(self):
        self.assertEqual(next_interval_days(7, None, NOW), 7)

    def test_early_mark_keeps_interval(self):
        self.assertEqual(next_interval_days(7, NOW - 2 * DAY, NOW), 7)

    def test_on_time_mark_doubles_interval(self):
        self.assertEqual(next_interval_days(7, NOW - 7 * DAY, NOW), 14)

    def test_mark_up_to_one_interval_late_still_doubles(self):
        self.assertEqual(next_interval_days(7, NOW - 14 * DAY, NOW), 14)

    def test_mark_more_than_one_interval_late_resets(self):
        self.assertEqual(next_interval_days(7, NOW - 30 * DAY, NOW), 7)
        self.assertEqual(next_interval_days(100, NOW - 500 * DAY, NOW), 7)

    def test_interval_is_capped(self):
        self.assertEqual(next_interval_days(300, NOW - 300 * DAY, NOW), MAX_INTERVAL_DAYS)

    def test_unread_weight_is_fixed(self):
        self.assertEqual(review_weight(None, 0, NOW), UNREAD_WEIGHT)

    def test_weight_is_one_when_due(self):
        last_read = NOW - 14 * DAY
        self.assertAlmostEqual(review_weight(last_read, 14, NOW), 1.0)

    def test_weight_grows_when_overdue_and_is_capped(self):
        self.assertAlmostEqual(review_weight(NOW - 28 * DAY, 14, NOW), 2.0)
        self.assertEqual(review_weight(NOW - 1000 * DAY, 14, NOW), UNREAD_WEIGHT)

    def test_recent_read_has_minimum_weight(self):
        self.assertEqual(review_weight(NOW, 7, NOW), MIN_WEIGHT)

    def test_more_reads_means_longer_wait(self):
        last_read = NOW - 14 * DAY
        self.assertLess(review_weight(last_read, 14, NOW), review_weight(last_read, 7, NOW))

    def test_old_read_gets_reset_wait_and_is_due_after_marking(self):
        # A highlight last read in 2024, marked once under the old rules, with no stored interval.
        long_ago = datetime(2024, 6, 1).timestamp()
        self.write_state({str(NOTE_ID): {"favorite": False, "last_read": long_ago}})
        self.client.post(f"/update_last_read/{NOTE_ID}", headers=self.csrf_headers())
        with app.app_context():
            entry = load_state()[str(NOTE_ID)]
        self.assertEqual(entry["interval_days"], 7)
        self.assertEqual(entry["read_count"], 2)

    def test_focused_view_reports_overdue_highlight(self):
        long_ago = datetime(2024, 6, 1).timestamp()
        self.write_state({str(NOTE_ID): {"favorite": False, "last_read": long_ago}})
        response = self.client.get(f"/focused?book_id={BOOK_TWO}&index=0")
        self.assertIn(b"Current wait: 7 days.", response.data)
        self.assertIn(b"Overdue by", response.data)

    def test_marking_read_increments_count(self):
        self.write_state({})
        self.client.post(f"/update_last_read/{NOTE_ID}", headers=self.csrf_headers())
        self.client.post(f"/update_last_read/{NOTE_ID}", headers=self.csrf_headers())
        with app.app_context():
            self.assertEqual(read_count(load_state(), NOTE_ID), 2)

    def test_legacy_entry_without_count_counts_as_one_mark(self):
        self.write_state({str(NOTE_ID): {"favorite": False, "last_read": NOW}})
        self.client.post(f"/update_last_read/{NOTE_ID}", headers=self.csrf_headers())
        with app.app_context():
            self.assertEqual(read_count(load_state(), NOTE_ID), 2)

    def test_weighted_pick_prefers_unread(self):
        # Every highlight except THIRD_BOOK_ID was read just now, so it has minimum weight.
        now = datetime.now().timestamp()
        state = {
            str(i): {"favorite": False, "last_read": now, "read_count": 1}
            for i in (*FLASHBACK_IDS, NOTE_ID, FAVORITE_ID)
        }
        self.write_state(state)
        random.seed(1234)
        hits = 0
        with app.app_context():
            for _ in range(300):
                picked = _weighted_pick_ids(None, None, 1, now)
                hits += picked == [THIRD_BOOK_ID]
        self.assertGreater(hits, 240)

    def test_weighted_pick_returns_distinct_ids_and_respects_filters(self):
        self.write_state({str(FAVORITE_ID): {"favorite": True, "last_read": None}})
        with app.app_context():
            picked = _weighted_pick_ids(True, None, 3, time.time())
            self.assertEqual(picked, [FAVORITE_ID])
            picked = _weighted_pick_ids(None, None, 3, time.time())
        self.assertEqual(len(picked), 3)
        self.assertEqual(len(set(picked)), 3)
        self.assertNotIn(EMPTY_TEXT_ID, picked)

    def test_stats_on_empty_state(self):
        self.write_state({})
        with app.app_context():
            stats = get_review_stats(NOW)
        self.assertEqual(stats["total"], 6)
        self.assertEqual(stats["unread"], 6)
        self.assertEqual(stats["read"], 0)
        self.assertEqual(stats["due"], 6)
        self.assertEqual(stats["buckets"][0], ("Never read", 6))

    def test_stats_counts_reads_and_favorites(self):
        self.write_state({
            str(NOTE_ID): {"favorite": True, "last_read": NOW - 2 * DAY, "read_count": 3},
            str(FAVORITE_ID): {"favorite": False, "last_read": NOW - 60 * DAY, "read_count": 1},
        })
        with app.app_context():
            stats = get_review_stats(NOW)
        self.assertEqual(stats["read"], 2)
        self.assertEqual(stats["unread"], 4)
        self.assertEqual(stats["favorites"], 1)
        self.assertEqual(stats["marks"], 4)
        self.assertEqual(stats["read_last_7_days"], 1)
        self.assertEqual(stats["read_last_30_days"], 1)
        self.assertEqual(stats["marks_per_read"], 2.0)

    def test_stats_page_has_no_hud(self):
        self.write_state({})
        response = self.client.get("/stats")
        self.assertNotIn(b'id="prevHighlight"', response.data)
        self.assertNotIn(b'id="filter-menu"', response.data)

    def test_focused_view_shows_repetition_for_current_highlight(self):
        self.write_state({})
        response = self.client.get(f"/focused?book_id={BOOK_TWO}&index=0")
        self.assertIn(b"Never read.", response.data)

        self.client.post(f"/update_last_read/{NOTE_ID}", headers=self.csrf_headers())
        self.client.post(f"/update_last_read/{NOTE_ID}", headers=self.csrf_headers())
        response = self.client.get(f"/focused?book_id={BOOK_TWO}&index=0")
        self.assertIn(b"Marked read 2 times.", response.data)
        self.assertIn(b"Current wait: 7 days.", response.data)

    def test_stats_route_renders(self):
        self.write_state({})
        response = self.client.get("/stats")
        self.assertEqual(response.status_code, 200)
        self.assertIn(b"How random picks work", response.data)
        self.assertIn(b"Never read", response.data)


if __name__ == "__main__":
    unittest.main()
