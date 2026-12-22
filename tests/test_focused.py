"""Focused view."""
import unittest
import re
from html import unescape
from unittest import mock
from urllib.parse import parse_qs, urlsplit

from app import app
from app.utils import toggle_favorite
from tests.helpers import BOOK_ONE, BOOK_TWO, CapsuleTestCase, FAVORITE_ID, NOTE_ID, THIRD_BOOK_ID, _uid


class TestRequestedHighlight(CapsuleTestCase):
    """Focused view shows the highlight it is asked for by id, and its arrows step from it."""

    def archive(self, *annotation_ids):
        for annotation_id in annotation_ids:
            self.client.post(f"/toggle_archived/{annotation_id}", headers=self.csrf_headers())

    def open(self, url):
        response = self.client.get(url)
        self.assertEqual(response.status_code, 200, url)
        return response.get_data(as_text=True)

    def arrows(self, html):
        """The highlight each arrow link leads to."""
        targets = []
        for name in ("first", "prev", "next", "last"):
            href = re.search(rf'<a[^>]*?href="([^"]*)"[^>]*?id="{name}-link"', html).group(1)
            query = parse_qs(urlsplit(unescape(href)).query)
            targets.append(query["annotation_id"][0])
        return targets

    def test_arrows_lead_to_neighbouring_highlights_by_id(self):
        html = self.open(f"/focused?book_id={BOOK_ONE}&index=1")
        self.assertEqual(self.arrows(html), [_uid(3), _uid(3), _uid(1), _uid(1)])

    def test_arrows_stop_at_the_ends(self):
        html = self.open(f"/focused?book_id={BOOK_ONE}&index=0")
        self.assertEqual(self.arrows(html)[1], _uid(3))
        html = self.open(f"/focused?book_id={BOOK_ONE}&index=2")
        self.assertEqual(self.arrows(html)[2], _uid(1))

    def test_archived_highlight_is_shown_in_its_place_in_the_book(self):
        self.archive(_uid(2))
        html = self.open(f"/focused?book_id={BOOK_ONE}&annotation_id={_uid(2)}")
        self.assertIn("Flashback two years ago", html)
        self.assertIn("2 / 3", html)
        self.assertEqual(self.arrows(html), [_uid(3), _uid(3), _uid(1), _uid(1)])

    def test_archived_highlight_is_placed_newest_first_across_all_books(self):
        self.archive(NOTE_ID)
        html = self.open(f"/focused?annotation_id={NOTE_ID}")
        self.assertIn("2 / 6", html)
        self.assertEqual(self.arrows(html)[1:3], [FAVORITE_ID, THIRD_BOOK_ID])

    def test_archived_highlight_is_shown_when_asked_for_by_id(self):
        self.archive(NOTE_ID)
        html = self.open(f"/focused?book_id={BOOK_TWO}&annotation_id={NOTE_ID}")
        self.assertIn("Highlight with a note", html)
        self.assertIn("1 / 2", html)

    def test_unknown_highlight_is_404(self):
        response = self.client.get(f"/focused?book_id={BOOK_TWO}&annotation_id=nope")
        self.assertEqual(response.status_code, 404)


class TestFocusedViewStar(CapsuleTestCase):
    """Focused view starts with "favorites only" off, and obeys it once turned on there."""

    def page(self, url):
        response = self.get_unmarked(url)
        self.assertEqual(response.status_code, 200, url)
        return response.get_data(as_text=True)

    def star_on(self, html):
        return 'id="favorites-only" aria-pressed="true"' in html

    def next_after_toggle(self, html):
        """Where pressing the star leads."""
        tag = re.search(r'<button[^>]*id="favorites-only"[^>]*>', html).group(0)
        return unescape(re.search(r'data-next="([^"]*)"', tag).group(1))

    def favorite(self, *annotation_ids):
        with app.app_context():
            for annotation_id in annotation_ids:
                toggle_favorite(annotation_id)

    def test_entering_turns_it_off_everywhere(self):
        for url in ("/focused", f"/focused?book_id={BOOK_TWO}", f"/focused?book_id={BOOK_TWO}&index=0",
                    f"/focused?book_id={BOOK_TWO}&annotation_id={NOTE_ID}&context=1"):
            self.favorites_only()
            html = self.page(url)
            self.assertFalse(self.star_on(html), url)
            self.assertNotIn('id="favorites-notice"', html, url)
            self.assertIn("Highlight with a note", self.page(f"/book/{BOOK_TWO}"))

    def test_entering_from_a_timestamp_turns_it_off(self):
        self.favorites_only()
        response = self.client.get(f"/focus/{NOTE_ID}?book_id={BOOK_TWO}", follow_redirects=True)
        self.assertFalse(self.star_on(response.get_data(as_text=True)))

    def test_turned_on_there_it_applies_and_says_so(self):
        self.favorite(_uid(1), _uid(2))
        start = self.page(f"/focused?book_id={BOOK_ONE}&index=2")
        self.favorites_only()
        html = self.page(self.next_after_toggle(start))
        self.assertTrue(self.star_on(html))
        self.assertIn('id="favorites-notice"', html)
        self.assertIn("2 / 2", html)

    def test_it_stays_on_while_moving_within_the_view(self):
        self.favorite(_uid(1), _uid(2))
        start = self.page(f"/focused?book_id={BOOK_ONE}")
        self.favorites_only()
        html = self.page(self.next_after_toggle(start))
        urls = [re.search(rf'<a[^>]*?href="([^"]*)"[^>]*?id="{n}-link"', html).group(1) for n in ("first", "next")]
        urls.append(re.search(r'href="(/focus/[^"]*)"', html).group(1))
        for url in urls:
            response = self.client.get(unescape(url), follow_redirects=True)
            self.assertTrue(self.star_on(response.get_data(as_text=True)), url)

    def test_turning_it_off_there_keeps_the_highlight_on_screen(self):
        self.favorite(_uid(2))
        self.favorites_only()
        start = self.page(f"/focused?book_id={BOOK_ONE}&stay=1")
        self.favorites_only(on=False)
        html = self.page(self.next_after_toggle(start))
        self.assertIn("Flashback two years ago", html)
        self.assertIn("2 / 3", html)

    def test_with_no_favorites_it_says_so_and_can_be_turned_off(self):
        start = self.page(f"/focused?book_id={BOOK_ONE}")
        self.favorites_only()
        html = self.page(self.next_after_toggle(start))
        self.assertIn("No highlights to show", html)
        self.assertIn('id="favorites-off"', html)

    def test_the_archived_view_leaves_it_alone(self):
        self.favorites_only()
        self.page("/focused?archived=1")
        self.assertTrue(self.star_on(self.page("/stats")))


class TestFocusedAllBooks(CapsuleTestCase):
    def test_only_the_highlight_on_screen_is_loaded_in_full(self):
        for url in ("/focused?index=2", f"/focused?annotation_id={NOTE_ID}", f"/focused?near={NOTE_ID}"):
            with mock.patch("app.routes.focused.get_related_annotations", return_value=[]), \
                    mock.patch("app.models.highlights.chapter_array_to_str", return_value="Chapter") as loaded:
                response = self.client.get(url)
            self.assertEqual(response.status_code, 200, url)
            self.assertEqual(loaded.call_count, 1, url)


if __name__ == "__main__":
    unittest.main()
