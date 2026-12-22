"""The daily digest."""
import unittest
import json
import re
import time
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from app import app
from tests.helpers import (
    CapsuleTestCase,
    EMPTY_TEXT_ID,
    FAVORITE_ID,
    FLASHBACK_IDS,
    NOTE_ID,
    THIRD_BOOK_ID,
    _uid,
)


def paris_today():
    return datetime.now(ZoneInfo("Europe/Paris")).date()


class TestDigest(CapsuleTestCase):
    def write_state(self, entries):
        with open(self.state_path, "w") as f:
            json.dump(entries, f)

    def read_just_now(self, *annotation_ids):
        now = time.time()
        return {
            str(i): {"favorite": False, "last_read": now, "read_count": 1, "interval_days": 7}
            for i in annotation_ids
        }

    def stored_today(self):
        with open(self.digest_path) as f:
            return json.load(f)[paris_today().isoformat()]

    def test_digest_page_has_three_unread_highlights_and_no_empty_one(self):
        response = self.client.get("/digest/today")
        self.assertEqual(response.status_code, 200)
        picked = self.stored_today()
        self.assertEqual(len(picked), 3)
        self.assertEqual(len(set(picked)), 3)
        self.assertNotIn(EMPTY_TEXT_ID, picked)

    def test_digest_is_stable_after_marking_and_opening_does_not_mark(self):
        self.client.get("/digest/today")
        before = self.stored_today()
        marks = self.read_just_now(*before)  # mark all three read
        self.write_state(marks)
        response = self.client.get("/digest/today")
        self.assertEqual(self.stored_today(), before)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(self.client.get("/digest/today.txt").status_code, 200)
        with open(self.state_path) as f:
            self.assertEqual(json.load(f), marks)  # opening the digest added no marks

    def test_due_highlights_are_picked_before_not_due_ones(self):
        # 1-3 were read just now (not due yet). 4-6 are unread, which counts as due.
        self.write_state(self.read_just_now(*FLASHBACK_IDS))
        self.client.get("/digest/today")
        self.assertEqual(set(self.stored_today()), {NOTE_ID, FAVORITE_ID, THIRD_BOOK_ID})

    def test_digest_fills_with_not_due_highlights_when_few_are_due(self):
        self.write_state(self.read_just_now(*map(_uid, (2, 3, 4, 5, 6))))  # only 1 is due
        self.client.get("/digest/today")
        picked = self.stored_today()
        self.assertEqual(len(picked), 3)
        self.assertEqual(len(set(picked)), 3)
        self.assertIn(_uid(1), picked)

    def test_text_version_for_shortcut(self):
        self.client.get("/digest/today")
        response = self.client.get("/digest/today.txt")
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.mimetype.startswith("text/plain"))
        body = response.get_data(as_text=True)
        today = paris_today().isoformat()
        label = paris_today().strftime("%A %d %B %Y")
        self.assertTrue(body.startswith(f"{label}\n"))
        self.assertNotIn("Capsule digest", body)
        self.assertIn("1. ", body)
        self.assertIn(f"/digest/{today}", body)

    def test_stored_past_digest_is_shown_without_creating_one(self):
        with open(self.digest_path, "w") as f:
            json.dump({"2026-01-02": list(FLASHBACK_IDS)}, f)
        response = self.client.get("/digest/2026-01-02")
        self.assertEqual(response.status_code, 200)
        self.assertIn(b"Flashback one year ago", response.data)

    def test_missing_past_future_and_malformed_days_are_404(self):
        tomorrow = (paris_today() + timedelta(days=1)).isoformat()
        for path in ("/digest/2000-01-01", f"/digest/{tomorrow}", "/digest/yesterday",
                     "/digest/2026-13-01", "/digest/2026-1-1", "/digest/2000-01-01.txt"):
            self.assertEqual(self.client.get(path).status_code, 404, path)

    def test_empty_digest_says_so(self):
        with open(self.digest_path, "w") as f:
            json.dump({paris_today().isoformat(): []}, f)
        self.assertIn("No highlights to show yet.", self.client.get("/digest/today.txt").get_data(as_text=True))
        self.assertIn(b"No highlights to show yet.", self.client.get("/digest/today").data)

    def test_digest_requires_login(self):
        anonymous = app.test_client()
        self.assertEqual(anonymous.get("/digest/today").status_code, 401)
        self.assertEqual(anonymous.get("/digest/today.txt").status_code, 401)

    def test_digest_page_has_no_filter_or_navigation_hud(self):
        response = self.client.get("/digest/today")
        self.assertNotIn(b"prevHighlight", response.data)

    def store_digest_days(self, *days):
        with open(self.digest_path, "w") as f:
            json.dump({day: [NOTE_ID] for day in days}, f)

    def day_links(self, path):
        response = self.client.get(path)
        self.assertEqual(response.status_code, 200, path)
        return dict(re.findall(r'<a rel="(prev|next)" href="([^"]+)"', response.get_data(as_text=True)))

    def test_past_day_links_to_the_nearest_stored_days(self):
        self.store_digest_days("2026-01-09", "2026-01-02", "2026-01-05")  # not in date order
        self.assertEqual(
            self.day_links("/digest/2026-01-05"),
            {"prev": "/digest/2026-01-02", "next": "/digest/2026-01-09"},
        )

    def test_oldest_day_has_no_previous_link_and_newest_past_day_leads_to_today(self):
        self.store_digest_days("2026-01-02")  # today's digest is not stored
        self.assertEqual(self.day_links("/digest/2026-01-02"), {"next": "/digest/today"})

    def test_todays_digest_links_back_but_not_forward(self):
        self.store_digest_days("2026-01-02", "2026-01-05", "2999-01-01")
        for path in ("/digest/today", f"/digest/{paris_today().isoformat()}"):
            self.assertEqual(self.day_links(path), {"prev": "/digest/2026-01-05"}, path)

    def test_digest_page_has_a_hidden_offline_note_for_the_service_worker(self):
        page = self.client.get("/digest/today").get_data(as_text=True)
        # sw.js shows the line by removing "hidden" from exactly this text.
        self.assertIn("<p data-offline-note hidden", page)

    def test_digest_page_names_its_day_for_the_offline_copy(self):
        # The service worker reads this to keep the latest digest, not the last one looked at.
        self.store_digest_days("2026-01-02")
        today = paris_today().isoformat()
        for path, day in (("/digest/today", today), (f"/digest/{today}", today), ("/digest/2026-01-02", "2026-01-02")):
            self.assertEqual(self.client.get(path).headers.get("X-Digest-Day"), day, path)

    def test_only_digest_has_no_day_links(self):
        self.assertEqual(self.day_links("/digest/today"), {})


if __name__ == "__main__":
    unittest.main()
