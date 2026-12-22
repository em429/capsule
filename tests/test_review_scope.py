import re
import unittest
from html import unescape
from urllib.parse import parse_qs, urlsplit

from app import app
from app.freeform import add_highlight
from app.utils import add_tags, toggle_archived, toggle_favorite, undo_last_read, update_last_read
from tests.test_app import BOOK_ONE, BOOK_TWO, CapsuleTestCase, FAVORITE_ID, NOTE_ID, THIRD_BOOK_ID, _uid

BOOK_ONE_IDS = {_uid(1), _uid(2), _uid(3)}


class ScopeTestCase(CapsuleTestCase):
    def tag(self, name, *ids):
        with app.app_context():
            for annotation_id in ids:
                add_tags(annotation_id, [name])

    def read(self, *ids):
        with app.app_context():
            for annotation_id in ids:
                update_last_read(annotation_id)

    def open(self, url):
        response = self.client.get(url, follow_redirects=True)
        self.assertEqual(response.status_code, 200)
        return response.get_data(as_text=True)

    def shown(self, html):
        """The id of the highlight on a session page, or None."""
        found = re.findall(r'class="favorite-btn"\s+data-annotation-id="([^"]*)"', html)
        self.assertLessEqual(len(found), 1)
        return found[0] if found else None

    def position(self, html):
        return re.search(r'id="session-count">(\d+ of \d+)<', html).group(1)

    def link(self, html, name):
        """Where the prev or next link leads, or None."""
        found = re.search(rf'<a[^>]*?href="([^"]*)"[^>]*?data-step="{name}"', html)
        return unescape(found.group(1)) if found else None

    def walk(self, url):
        """Every highlight of a session, following "next" from the start."""
        ids, html = [], self.open(url)
        while self.shown(html):
            ids.append(self.shown(html))
            html = self.open(self.link(html, "next"))
        return ids


class TestReviewButtons(ScopeTestCase):
    def buttons(self, url):
        """The text and address of the review buttons on a page."""
        found = re.findall(r'<a href="(/review\?[^"]*)"[^>]*>(Review [^<]*)</a>', self.open(url))
        return {text: unescape(href) for href, text in found}

    def test_a_book_offers_what_is_due_and_everything(self):
        self.read(_uid(1))
        buttons = self.buttons(f"/book/{BOOK_ONE}")
        self.assertEqual(list(buttons), ["Review 2 due", "Review all"])
        self.assertEqual(set(self.walk(buttons["Review 2 due"])), {_uid(2), _uid(3)})
        self.assertEqual(set(self.walk(buttons["Review all"])), BOOK_ONE_IDS)

    def test_with_nothing_due_there_is_still_review_all(self):
        self.read(*BOOK_ONE_IDS)
        buttons = self.buttons(f"/book/{BOOK_ONE}")
        self.assertEqual(list(buttons), ["Review all"])
        self.assertEqual(set(self.walk(buttons["Review all"])), BOOK_ONE_IDS)

    def test_a_tag_offers_both(self):
        self.tag("Stoic & calm", _uid(1), NOTE_ID)
        buttons = self.buttons("/tag?name=Stoic+%26+calm")
        self.assertEqual(list(buttons), ["Review 2 due", "Review all"])
        self.assertEqual(set(self.walk(buttons["Review all"])), {_uid(1), NOTE_ID})
        self.assertEqual(set(self.walk(buttons["Review 2 due"])), {_uid(1), NOTE_ID})

    def test_the_vocabulary_tag_can_be_reviewed(self):
        self.tag("vocabulary", NOTE_ID)
        buttons = self.buttons("/tag?name=vocabulary")
        self.assertEqual(self.walk(buttons["Review 1 due"]), [NOTE_ID])
        self.assertEqual(self.walk(buttons["Review all"]), [NOTE_ID])

    def test_a_page_with_nothing_to_review_has_no_buttons(self):
        with app.app_context():
            toggle_archived(THIRD_BOOK_ID)
        self.assertEqual(self.buttons("/book/3"), {})
        self.assertEqual(self.buttons("/tag?name=unused"), {})

    def test_favorites_only_narrows_the_count_and_the_session(self):
        with app.app_context():
            toggle_favorite(FAVORITE_ID)
        self.favorites_only()
        buttons = self.buttons(f"/book/{BOOK_TWO}")
        self.assertEqual(list(buttons), ["Review 1 due", "Review all"])
        self.assertEqual(self.walk(buttons["Review all"]), [FAVORITE_ID])
        self.assertEqual(self.buttons(f"/book/{BOOK_ONE}"), {})

    def test_the_pages_read_filter_does_not_narrow_a_review(self):
        self.read(_uid(1))
        buttons = self.buttons(f"/book/{BOOK_ONE}?read=read")
        self.assertEqual(set(self.walk(buttons["Review all"])), BOOK_ONE_IDS)


class TestScopedSessions(ScopeTestCase):
    def test_a_due_round_holds_ten_and_the_next_one_stays_in_the_book(self):
        with app.app_context():
            for number in range(15):
                add_highlight("other", "Many", f"Passage {number}", "")
        book = re.search(r'href="/book/(-\d+)"', self.open("/books?show=other")).group(1)
        html = self.open(f"/review?book_id={book}")
        self.assertEqual(self.position(html), "1 of 10")
        for _ in range(10):
            self.read(self.shown(html))
            html = self.open(self.link(html, "next"))
        self.assertIn("10 of 10 marked read. 5 still due.", html)
        self.assertIn(f'href="/review?book_id={book}"', html)
        self.assertIn(f'href="/book/{book}"', html)

    def test_review_all_has_no_limit_and_a_short_address(self):
        with app.app_context():
            for number in range(300):
                add_highlight("other", "Many", f"Passage {number}", "")
        book = re.search(r'href="/book/(-\d+)"', self.open("/books?show=other")).group(1)
        html = self.open(f"/review?book_id={book}&all=1")
        self.assertEqual(self.position(html), "1 of 300")
        self.assertLess(len(self.link(html, "next")), 300)

    def test_review_all_puts_due_ones_first(self):
        self.read(_uid(1), _uid(2))
        self.assertEqual(self.walk(f"/review?book_id={BOOK_ONE}&all=1")[0], _uid(3))

    def test_marking_does_not_reorder_the_session(self):
        start = self.client.get(f"/review?book_id={BOOK_ONE}&all=1").headers["Location"]
        order = self.walk(start)
        html, seen = self.open(start), []
        while self.shown(html):
            seen.append(self.shown(html))
            following = self.link(html, "next")
            self.read(self.shown(html))
            html = self.open(following)
        self.assertEqual(seen, order)
        self.assertIn("3 of 3 marked read", html)

    def test_each_step_has_its_place_and_neighbours(self):
        first = self.open(f"/review?book_id={BOOK_ONE}&all=1")
        self.assertEqual(self.position(first), "1 of 3")
        self.assertIsNone(self.link(first, "prev"))
        second = self.open(self.link(first, "next"))
        self.assertEqual(self.position(second), "2 of 3")
        self.assertEqual(self.shown(self.open(self.link(second, "prev"))), self.shown(first))
        self.assertIn('id="read-next"', second)

    def test_going_back_after_undo_shows_the_same_highlight(self):
        first = self.open(f"/review?book_id={BOOK_ONE}&all=1")
        here = self.link(self.open(self.link(first, "next")), "prev")
        with app.app_context():
            stamp = update_last_read(self.shown(first))
            undo_last_read(self.shown(first), stamp)
        self.assertEqual(self.shown(self.open(here)), self.shown(first))

    def test_archiving_one_skips_no_other(self):
        first = self.open(f"/review?book_id={BOOK_ONE}&all=1")
        second = self.open(self.link(first, "next"))
        third = self.open(self.link(second, "next"))
        following = self.link(first, "next")
        with app.app_context():
            toggle_archived(self.shown(first))
        html = self.open(following)
        self.assertEqual(self.shown(html), self.shown(second))
        self.assertEqual(self.position(html), "1 of 2")
        self.assertEqual(self.shown(self.open(self.link(html, "next"))), self.shown(third))

    def test_the_session_names_the_book_or_tag_and_links_back(self):
        self.tag("Calm", _uid(1))
        for url, back, name in (
            (f"/review?book_id={BOOK_ONE}", f"/book/{BOOK_ONE}", "Book One"),
            ("/review?tag=calm&all=1", "/tag?name=Calm", "Calm"),
        ):
            html = self.open(url)
            self.assertRegex(html, rf'id="session-scope"[^>]*>\s*Reviewing <a href="{re.escape(back)}"[^>]*>{name}</a>')

    def test_book_sessions_leave_vocabulary_words_out(self):
        self.tag("vocabulary", _uid(1))
        self.assertEqual(set(self.walk(f"/review?book_id={BOOK_ONE}&all=1")), {_uid(2), _uid(3)})
        self.assertEqual(set(self.walk(f"/review?book_id={BOOK_ONE}")), {_uid(2), _uid(3)})

    def test_a_book_of_only_vocabulary_words_can_still_be_reviewed(self):
        self.tag("vocabulary", THIRD_BOOK_ID)
        self.assertEqual(self.walk("/review?book_id=3&all=1"), [THIRD_BOOK_ID])
        self.assertEqual(self.walk("/review?book_id=3"), [THIRD_BOOK_ID])

    def test_an_unknown_book_or_tag_is_not_found(self):
        for url in ("/review?book_id=999", "/review?tag=nothing&all=1"):
            self.assertEqual(self.client.get(url, follow_redirects=True).status_code, 404, url)

    def test_the_general_review_is_as_before(self):
        response = self.client.get("/review")
        self.assertEqual(list(parse_qs(urlsplit(response.headers["Location"]).query)), ["ids"])


if __name__ == "__main__":
    unittest.main()
