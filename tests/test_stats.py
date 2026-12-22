"""Links from the stats page and the favorites summary."""
import unittest
import re

from app import app
from app.freeform import add_highlight
from app.utils import toggle_favorite
from tests.helpers import CapsuleTestCase, FAVORITE_ID, NOTE_ID, THIRD_BOOK_ID


class TestStatsLinks(CapsuleTestCase):
    def test_stats_cards_link_to_the_pages_that_list_them(self):
        html = self.client.get("/stats").get_data(as_text=True)
        links = dict(
            (label, href)
            for href, label in re.findall(r'<a href="([^"]+)"[^>]*>\s*<p[^>]*>([^<]+?) →', html)
        )
        self.assertEqual(links, {
            "Highlights": "/books",
            "Due for review": "/due",
            "Favorites": "/favorites",
            "Archived": "/archived",
            "Vocabulary": "/tag?name=vocabulary",
        })


class TestFavoritesSummary(CapsuleTestCase):
    def summary(self):
        html = self.client.get("/favorites").get_data(as_text=True)
        found = re.search(r'<p id="favorites-summary"[^>]*>(.*?)</p>', html, re.S)
        return " ".join(found.group(1).split()) if found else None

    def favorite(self, *annotation_ids):
        with app.app_context():
            for annotation_id in annotation_ids:
                toggle_favorite(annotation_id)

    def test_one_highlight_in_one_book(self):
        self.favorite(FAVORITE_ID)
        self.assertEqual(self.summary(), "1 highlight favorited across 1 book")

    def test_counts_highlights_and_books(self):
        self.favorite(FAVORITE_ID, NOTE_ID, THIRD_BOOK_ID)
        self.assertEqual(self.summary(), "3 highlights favorited across 2 books")

    def test_other_items_are_not_counted_as_books(self):
        with app.app_context():
            article = add_highlight("other", "Essays", "From an article")
            physical = add_highlight("book", "Physical Book", "From paper")
        self.favorite(FAVORITE_ID, article, physical)
        self.assertEqual(self.summary(), "3 highlights favorited across 2 books and 1 other item")

    def test_only_other_items(self):
        with app.app_context():
            essay = add_highlight("other", "Essays", "From an article")
            talk = add_highlight("other", "Talks", "From a talk")
        self.favorite(essay, talk)
        self.assertEqual(self.summary(), "2 highlights favorited across 2 other items")

    def test_archived_favorites_are_not_counted(self):
        self.favorite(FAVORITE_ID, THIRD_BOOK_ID)
        self.client.post(f"/toggle_archived/{THIRD_BOOK_ID}", headers=self.csrf_headers())
        self.assertEqual(self.summary(), "1 highlight favorited across 1 book")

    def test_no_summary_without_favorites(self):
        self.assertIsNone(self.summary())


if __name__ == "__main__":
    unittest.main()
