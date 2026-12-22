"""The extra highlight under the digest, from the same week in an earlier year."""
import json
import os
import sqlite3
import unittest
from datetime import datetime
from zoneinfo import ZoneInfo

from tests.test_app import (
    BOOK_ONE,
    CapsuleTestCase,
    _annot_data,
    _uid,
    create_database,
    database_at,
)

PICKED = _uid(1)  # the stored digest of every day used here
DAY = "2026-03-10"


def saved_on(year, month, day, hour=12):
    return datetime(year, month, day, hour, tzinfo=ZoneInfo("Europe/Paris")).timestamp()


class TestDigestFlashback(CapsuleTestCase):
    def library(self, *rows):
        """A library holding the digest's own pick and `rows` of (row id, timestamp, text)."""
        path = os.path.join(self._tmpdir.name, f"{self.id()}.db")
        create_database(path, with_rows=False)
        conn = sqlite3.connect(path)
        conn.executemany(
            "INSERT INTO annotations (id, annot_id, book, timestamp, annot_data) VALUES (?, ?, ?, ?, ?)",
            [(row_id, _uid(row_id), BOOK_ONE, timestamp, _annot_data(text))
             for row_id, timestamp, text in ((1, saved_on(2020, 7, 1), "The pick"), *rows)],
        )
        conn.commit()
        conn.close()
        context = database_at(path)
        context.__enter__()
        self.addCleanup(context.__exit__, None, None, None)

    def page(self, day=DAY, suffix=""):
        with open(self.digest_path, "w") as f:
            json.dump({day: [PICKED]}, f)
        response = self.client.get(f"/digest/{day}{suffix}")
        self.assertEqual(response.status_code, 200)
        return response.get_data(as_text=True)

    def test_shows_a_highlight_from_an_earlier_year_below_the_digest(self):
        self.library((2, saved_on(2023, 3, 10), "Three years back"))
        page = self.page()
        self.assertIn("Flashback from same week 3 years ago", page)
        self.assertLess(page.index("The pick"), page.index("Flashback from same week 3 years ago"))
        self.assertLess(page.index("Flashback from same week 3 years ago"), page.index("Three years back"))

    def test_one_year_is_singular(self):
        self.library((2, saved_on(2025, 3, 10), "Last year"))
        self.assertIn("Flashback from same week 1 year ago", self.page())

    def test_the_week_reaches_three_days_either_side(self):
        for when, same_week in (((2025, 3, 7, 0), True), ((2025, 3, 13, 23), True),
                                ((2024, 3, 6, 23), False), ((2024, 3, 14, 0), False)):
            with self.subTest(when=when):
                self.doCleanups()
                path = os.path.join(self._tmpdir.name, f"{self.id()}.db")
                if os.path.exists(path):
                    os.remove(path)
                self.library((2, saved_on(*when), "Near the edge"))
                page = self.page()
                self.assertIn("Near the edge", page)
                self.assertEqual("Flashback from same week" in page, same_week)

    def test_without_one_from_the_week_shows_any_older_highlight(self):
        self.library((2, saved_on(2023, 8, 1), "Another season"))
        page = self.page()
        self.assertIn("Flashback from 2 years ago", page)  # whole years: not yet three
        self.assertIn("Another season", page)

    def test_one_from_the_week_wins_over_the_others(self):
        self.library(
            (2, saved_on(2024, 3, 10), "Same week"),
            *((i, saved_on(2023, 8, 1), f"Another season {i}") for i in range(3, 13)),
        )
        page = self.page()
        self.assertIn("Same week", page)
        self.assertNotIn("Another season", page)

    def test_the_week_crosses_the_new_year(self):
        self.library((2, saved_on(2023, 12, 31), "New year's eve"))
        self.assertIn("Flashback from same week 2 years ago", self.page("2026-01-02"))

    def test_nothing_under_a_year_old_is_a_flashback(self):
        self.library((2, saved_on(2026, 3, 8), "Two days before"), (3, saved_on(2025, 3, 14), "Not quite"))
        page = self.page()
        self.assertNotIn("Flashback", page)
        self.assertNotIn("Two days before", page)
        self.assertNotIn("Not quite", page)

    def test_only_one_and_the_same_one_every_time(self):
        self.library(*((i, saved_on(2024, 3, 10), f"Candidate {i}.") for i in range(2, 12)))
        shown = [sorted(f"Candidate {i}." for i in range(2, 12) if f"Candidate {i}." in self.page())
                 for _ in range(3)]
        self.assertEqual(len(shown[0]), 1)
        self.assertEqual(shown, [shown[0]] * 3)

    def test_never_repeats_one_of_the_digest_picks(self):
        self.library()
        conn = sqlite3.connect(os.path.join(self._tmpdir.name, f"{self.id()}.db"))
        conn.execute("UPDATE annotations SET timestamp = ?", (saved_on(2024, 3, 10),))
        conn.commit()
        conn.close()
        self.assertNotIn("Flashback", self.page())

    def test_leaves_out_archived_and_vocabulary_highlights(self):
        self.library(
            (2, saved_on(2024, 3, 10), "Archived one"),
            (3, saved_on(2024, 3, 10), "A looked-up word"),
        )
        with open(self.state_path, "w") as f:
            json.dump({_uid(2): {"archived": True}, _uid(3): {"tags": ["vocabulary"]}}, f)
        self.assertNotIn("Flashback", self.page())

    def test_text_version_has_it_after_the_picks(self):
        self.library((2, saved_on(2023, 3, 10), "Three years back"))
        lines = self.page(suffix=".txt").splitlines()
        heading = lines.index("Flashback from same week 3 years ago")
        self.assertGreater(heading, lines.index("1. The pick"))
        self.assertEqual(lines[heading + 1:heading + 3], ["Three years back", "   Book One · Chapter"])
        self.assertTrue(lines[-1].endswith(f"/digest/{DAY}"))


if __name__ == "__main__":
    unittest.main()
