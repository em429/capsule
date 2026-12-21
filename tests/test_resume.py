import re
import unittest
from html import unescape

from app import app
from app.utils import load_state, toggle_archived, update_last_read
from tests.test_app import BOOK_ONE, BOOK_TWO, FAVORITE_ID, NOTE_ID, CapsuleTestCase, _uid

# Book One in book order. All three have the same position, so the time decides.
FIRST, SECOND, THIRD = _uid(3), _uid(2), _uid(1)


class TestResume(CapsuleTestCase):
    """Focused view of a book opens where stepping through it last stopped."""

    def open(self, url):
        response = self.client.get(url)
        self.assertEqual(response.status_code, 200, url)
        return response.get_data(as_text=True)

    def shown(self, html):
        return re.search(r'class="favorite-btn"\s+data-annotation-id="([^"]*)"', html).group(1)

    def arrow(self, html, name):
        return unescape(re.search(rf'<a[^>]*?href="([^"]*)"[^>]*?id="{name}-link"', html).group(1))

    def resumed(self, book_id=BOOK_ONE):
        return self.shown(self.open(f"/focused?book_id={book_id}"))

    def step_to(self, name, book_id=BOOK_ONE, start=None):
        """Tap an arrow in focused view and return the highlight it leads to."""
        html = self.open(start or f"/focused?book_id={book_id}&index=0")
        return self.shown(self.open(self.arrow(html, name)))

    def test_a_book_not_stepped_through_starts_at_its_first_highlight(self):
        self.assertEqual(self.resumed(), FIRST)

    def test_opens_at_the_highlight_last_stepped_to(self):
        self.assertEqual(self.step_to("next"), SECOND)
        self.assertEqual(self.resumed(), SECOND)

    def test_stepping_back_moves_the_place_back(self):
        self.step_to("last")
        self.step_to("first", start=f"/focused?book_id={BOOK_ONE}")
        self.assertEqual(self.resumed(), FIRST)

    def test_each_book_keeps_its_own_place(self):
        self.step_to("next")
        self.assertEqual(self.resumed(BOOK_TWO), NOTE_ID)
        self.step_to("next", book_id=BOOK_TWO)
        self.assertEqual(self.resumed(BOOK_TWO), FAVORITE_ID)
        self.assertEqual(self.resumed(BOOK_ONE), SECOND)

    def test_the_arrows_of_the_context_view_move_the_place_too(self):
        self.step_to("next", start=f"/focused?book_id={BOOK_ONE}&index=0&context=1")
        self.assertEqual(self.resumed(), SECOND)

    def test_glancing_at_one_highlight_leaves_the_place_alone(self):
        self.step_to("next")
        # As from a timestamp, a search result or a related passage.
        self.open(f"/focused?book_id={BOOK_ONE}&annotation_id={THIRD}")
        self.open(f"/focused?book_id={BOOK_ONE}&index=0")
        self.assertEqual(self.resumed(), SECOND)

    def test_an_explicit_position_or_highlight_wins(self):
        self.step_to("last")
        self.assertEqual(self.shown(self.open(f"/focused?book_id={BOOK_ONE}&index=0")), FIRST)
        url = f"/focused?book_id={BOOK_ONE}&annotation_id={SECOND}"
        self.assertEqual(self.shown(self.open(url)), SECOND)

    def test_a_saved_highlight_the_filters_hide_resumes_at_the_one_after_it(self):
        self.step_to("next")
        with app.app_context():
            update_last_read(SECOND)
        self.apply_filters("off", "unread")
        self.assertEqual(self.resumed(), THIRD)

    def test_a_saved_highlight_archived_since_resumes_at_the_one_after_it(self):
        self.step_to("next")
        with app.app_context():
            toggle_archived(SECOND)
        self.assertEqual(self.resumed(), THIRD)

    def test_when_nothing_follows_the_hidden_one_it_resumes_at_the_last(self):
        self.step_to("last")
        with app.app_context():
            toggle_archived(THIRD)
        self.assertEqual(self.resumed(), SECOND)

    def test_all_books_and_the_archive_do_not_keep_a_place(self):
        with app.app_context():
            toggle_archived(NOTE_ID)
            toggle_archived(FAVORITE_ID)
        for url in ("/focused", f"/focused?book_id={BOOK_TWO}&archived=1"):
            self.assertNotIn("moved=", self.arrow(self.open(url), "next"), url)
        with app.app_context():
            self.assertFalse(any("place" in entry for entry in load_state().values()))

    def test_saving_the_place_changes_nothing_else_about_the_highlight(self):
        with app.app_context():
            update_last_read(SECOND)
            before = load_state()[SECOND]
        self.step_to("next")
        with app.app_context():
            after = load_state()[SECOND]
        self.assertIsInstance(after.pop("place"), float)
        self.assertEqual(after, before)


if __name__ == "__main__":
    unittest.main()
