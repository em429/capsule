"""Archived highlights."""
import unittest
from app import app
from app.models.books import get_books_with_annotations, get_recent_books
from app.models.digest import get_digest_annotations, get_or_create_digest
from app.models.reviewing import get_flashback_annotations, get_random_annotations
from app.models.stats import get_review_stats
from app.utils import toggle_favorite
from tests.helpers import (
    BOOK_ONE,
    BOOK_THREE,
    BOOK_TWO,
    CapsuleTestCase,
    EMPTY_TEXT_ID,
    FAVORITE_ID,
    FLASHBACK_IDS,
    NOTE_ID,
    THIRD_BOOK_ID,
    _uid,
)


class TestArchive(CapsuleTestCase):
    def archive(self, annotation_id):
        return self.client.post(f"/toggle_archived/{annotation_id}", headers=self.csrf_headers())

    def test_toggle_route_stores_and_restores(self):
        self.assertTrue(self.archive(NOTE_ID).get_json()["is_archived"])
        self.assertIn(b"Highlight with a note", self.client.get("/archived").data)
        self.assertFalse(self.archive(NOTE_ID).get_json()["is_archived"])
        self.assertIn(b"No archived highlights", self.client.get("/archived").data)
        self.assertIn(b"Highlight with a note", self.client.get(f"/book/{BOOK_TWO}").data)

    def test_toggle_requires_csrf_token(self):
        self.assertEqual(self.client.post(f"/toggle_archived/{NOTE_ID}").status_code, 403)

    def test_archived_highlight_is_hidden_from_every_view(self):
        with app.app_context():
            toggle_favorite(NOTE_ID)
        self.archive(NOTE_ID)
        for url in (
            f"/book/{BOOK_TWO}", "/favorites", "/highlights_with_notes", "/due",
            "/search?q=note", "/focused", f"/focused?book_id={BOOK_TWO}",
        ):
            response = self.client.get(url)
            self.assertEqual(response.status_code, 200, url)
            self.assertNotIn(b"Highlight with a note", response.data, url)
        with app.app_context():
            for _ in range(20):
                self.assertNotIn(NOTE_ID, [a["id"] for a in get_random_annotations()])
            self.assertEqual(get_review_stats()["total"], 5)
            self.assertEqual(get_review_stats()["favorites"], 0)
            counts = {b["book_id"]: b["annotation_count"] for b in get_books_with_annotations()}
        self.assertEqual(counts[BOOK_TWO], 1)

    def test_book_with_everything_archived_leaves_lists_but_page_still_loads(self):
        self.archive(THIRD_BOOK_ID)
        with app.app_context():
            self.assertNotIn(BOOK_THREE, [b["book_id"] for b in get_books_with_annotations()])
            self.assertNotIn(BOOK_THREE, [b["book_id"] for b in get_recent_books()])
        self.assertEqual(self.client.get(f"/book/{BOOK_THREE}").status_code, 200)

    def test_archived_highlights_leave_flashback(self):
        for annotation_id in FLASHBACK_IDS:
            self.archive(annotation_id)
        with app.app_context():
            self.assertEqual(get_flashback_annotations()["books"], [])

    def test_digest_skips_archived_highlights(self):
        self.archive(FAVORITE_ID)
        with app.app_context():
            for day in range(1, 21):
                self.assertNotIn(FAVORITE_ID, get_or_create_digest(f"2026-01-{day:02d}"))

    def test_archived_digest_pick_is_replaced_in_place(self):
        with app.app_context():
            before = get_or_create_digest("2026-01-01")
        self.archive(before[1])
        with app.app_context():
            after = get_or_create_digest("2026-01-01")
            self.assertEqual(get_or_create_digest("2026-01-01"), after)  # stored
        self.assertEqual([after[0], after[2]], [before[0], before[2]])
        self.assertNotIn(after[1], before)

    def test_digest_shrinks_when_there_is_no_replacement(self):
        with app.app_context():
            before = get_or_create_digest("2026-01-01")
        for annotation_id in set(map(_uid, range(1, 7))) - set(before[1:]):
            self.archive(annotation_id)
        with app.app_context():
            self.assertEqual(get_or_create_digest("2026-01-01"), before[1:])

    def test_past_digest_drops_archived_picks_without_replacing(self):
        with app.app_context():
            first = get_or_create_digest("2026-01-01")[0]
        self.archive(first)
        with app.app_context():
            ids = [a["id"] for a in get_digest_annotations("2026-01-01", create=False)]
        self.assertEqual(len(ids), 2)
        self.assertNotIn(first, ids)

    def test_stats_counts_archived_apart_from_totals(self):
        self.archive(NOTE_ID)
        self.archive(EMPTY_TEXT_ID)  # not a highlight, so not counted
        with app.app_context():
            stats = get_review_stats()
        self.assertEqual((stats["total"], stats["archived"]), (5, 1))

    def test_archived_timestamp_opens_focused_view_of_archived_only(self):
        self.archive(_uid(1))
        self.archive(_uid(2))
        link = f"/focus/hl-2?book_id={BOOK_ONE}&amp;archived=1"
        self.assertIn(link.encode(), self.client.get("/archived").data)
        self.favorites_only()  # doesn't apply here
        page = self.client.get(link.replace("&amp;", "&"), follow_redirects=True).data
        self.assertIn(b"Flashback two years ago", page)
        self.assertIn(b"1 / 2", page)  # oldest first, and 2 is older than 1
        self.assertIn(b"archived=1", page)

    def test_archived_focused_view_of_all_books_is_newest_first(self):
        # By book title, the older one would come first.
        self.archive(_uid(2))
        self.archive(NOTE_ID)
        page = self.client.get("/focused?archived=1").data
        self.assertIn(b"Highlight with a note", page)
        self.assertNotIn(b"Flashback two years ago", page)

    def test_archived_focused_view_with_nothing_archived(self):
        page = self.client.get(f"/focused?book_id={BOOK_ONE}&archived=1").data
        self.assertIn(b"No archived highlights", page)


if __name__ == "__main__":
    unittest.main()
