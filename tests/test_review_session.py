import re
import unittest
from html import unescape
from urllib.parse import parse_qs, urlsplit

from app import app
from app.freeform import add_highlight
from app.utils import toggle_archived, toggle_favorite, update_last_read
from tests.test_app import CapsuleTestCase, _uid

# Every highlight in the fixture library that has text. All unread, so all due.
ALL_IDS = {_uid(n) for n in range(1, 7)}


class SessionTestCase(CapsuleTestCase):
    def start(self):
        """Start a session and return its ids, in the order drawn."""
        response = self.client.get("/review")
        self.assertEqual(response.status_code, 302)
        target = urlsplit(response.headers["Location"])
        self.assertEqual(target.path, "/review")
        return parse_qs(target.query)["ids"][0].split(",")

    def step(self, ids, at):
        response = self.client.get("/review", query_string={"ids": ",".join(ids), "at": at})
        self.assertEqual(response.status_code, 200)
        return response.get_data(as_text=True)

    def shown(self, html):
        """The highlights with a card on the page."""
        return re.findall(r'class="favorite-btn"\s+data-annotation-id="([^"]*)"', html)

    def position(self, html):
        return re.search(r'id="session-count">(\d+ of \d+)<', html).group(1)

    def step_target(self, html, name):
        """The `at` that the prev or next link leads to, or None if there is no link."""
        found = re.search(rf'<a[^>]*?href="([^"]*)"[^>]*?data-step="{name}"', html)
        if not found:
            return None
        return int(parse_qs(urlsplit(unescape(found.group(1))).query)["at"][0])


class TestReviewSession(SessionTestCase):
    def test_starting_draws_the_due_highlights_once_each(self):
        ids = self.start()
        self.assertEqual(sorted(ids), sorted(ALL_IDS))

    def test_a_session_holds_at_most_ten(self):
        with app.app_context():
            for number in range(20):
                add_highlight("other", "Many", f"Passage {number}", "")
        ids = self.start()
        self.assertEqual(len(ids), 10)
        self.assertEqual(len(set(ids)), 10)

    def test_highlights_that_are_not_due_are_left_out(self):
        with app.app_context():
            update_last_read(_uid(4))
        self.assertEqual(set(self.start()), ALL_IDS - {_uid(4)})

    def test_the_filters_apply_and_the_page_says_so(self):
        with app.app_context():
            toggle_favorite(_uid(5))
        self.apply_filters("favorites", "off")
        ids = self.start()
        self.assertEqual(ids, [_uid(5)])
        self.assertIn("favorites only", self.step(ids, 0))

    def test_one_highlight_at_a_time_with_its_place_in_the_session(self):
        ids = self.start()
        html = self.step(ids, 3)
        self.assertEqual(self.shown(html), [ids[3]])
        self.assertEqual(self.position(html), "4 of 6")
        self.assertEqual(self.step_target(html, "prev"), 2)
        self.assertEqual(self.step_target(html, "next"), 4)

    def test_first_step_has_no_previous_link(self):
        ids = self.start()
        self.assertIsNone(self.step_target(self.step(ids, 0), "prev"))

    def test_a_due_highlight_offers_read_next_in_place_of_the_cards_button(self):
        ids = self.start()
        html = self.step(ids, 0)
        self.assertIn('id="read-next"', html)
        self.assertIn(f'data-annotation-id="{ids[0]}"', html)
        self.assertNotIn("last-read-btn", html)

    def test_one_already_marked_is_not_marked_again(self):
        ids = self.start()
        with app.app_context():
            update_last_read(ids[0])
        html = self.step(ids, 0)
        self.assertNotIn('id="read-next"', html)
        self.assertIn("Read just now", html)

    def test_the_end_counts_what_was_read(self):
        ids = self.start()
        with app.app_context():
            update_last_read(ids[0])
            update_last_read(ids[1])
        html = self.step(ids, len(ids))
        self.assertIn("Session done", html)
        self.assertIn("2 of 6 marked read", html)
        self.assertIn("4 still due", html)
        self.assertIn('href="/review"', html)
        self.assertEqual(self.shown(html), [])

    def test_one_archived_since_the_start_is_passed_over(self):
        ids = self.start()
        with app.app_context():
            toggle_archived(ids[2])
        html = self.step(ids, 2)
        self.assertEqual(self.shown(html), [ids[3]])
        self.assertEqual(self.position(html), "4 of 6")
        self.assertEqual(self.step_target(html, "prev"), 1)

    def test_ids_that_no_longer_exist_end_the_session(self):
        self.assertIn("Session done", self.step(["gone", "also-gone"], 0))

    def test_a_position_that_is_not_a_number_starts_at_the_beginning(self):
        ids = self.start()
        self.assertEqual(self.shown(self.step(ids, "x")), [ids[0]])
        self.assertEqual(self.shown(self.step(ids, -4)), [ids[0]])

    def test_nothing_due(self):
        with app.app_context():
            for annotation_id in ALL_IDS:
                update_last_read(annotation_id)
        response = self.client.get("/review")
        self.assertEqual(response.status_code, 200)
        self.assertIn(b"Nothing is due right now", response.data)

    def test_the_due_page_starts_a_session_and_stays_marked_during_it(self):
        self.assertIn(b'href="/review"', self.client.get("/due").data)
        html = self.step(self.start(), 0)
        self.assertRegex(html, r'href="/due"[^>]*\s+aria-current="page"')
        # The up and down buttons are for lists.
        self.assertNotIn('id="nextHighlight"', html)


class TestPaging(SessionTestCase):
    """What script.js needs to page with a swipe or the arrow keys, and to act on a key."""

    def link(self, html, name):
        return re.search(rf'<a[^>]*?data-step="{name}"[^>]*>', html).group(0)

    def test_focused_view_names_its_neighbours_and_marks_the_ends(self):
        first = self.client.get("/focused?book_id=1&index=0").get_data(as_text=True)
        self.assertIn("data-end", self.link(first, "prev"))
        self.assertNotIn("data-end", self.link(first, "next"))
        last = self.client.get("/focused?book_id=1&index=2").get_data(as_text=True)
        self.assertIn("data-end", self.link(last, "next"))
        self.assertNotIn("data-end", self.link(last, "prev"))

    def test_the_keys_are_listed_where_they_work(self):
        self.assertIn("f favorite", self.client.get("/focused").get_data(as_text=True))
        self.assertIn("f favorite", self.step(self.start(), 0))


if __name__ == "__main__":
    unittest.main()
