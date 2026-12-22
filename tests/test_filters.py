"""The page filters and "favorites only"."""
import unittest
import re
from html import unescape
from unittest import mock
from urllib.parse import parse_qs, urlsplit

from app import app
from app.freeform import add_highlight
from app.utils import toggle_favorite
from tests.helpers import BOOK_ONE, BOOK_TWO, CapsuleTestCase, FAVORITE_ID, NOTE_ID


class TestPageFilters(CapsuleTestCase):
    """The filter menu's choice is part of the page's own address, and goes no further."""

    FILTERABLE = ("/", f"/book/{BOOK_TWO}", "/highlights_with_notes", "/search?q=highlight")
    OTHERS = (
        "/books", "/due", "/focused", f"/focused?book_id={BOOK_TWO}", "/favorites",
        "/archived", "/freeform", "/stats", "/digest/today", "/search",
    )

    def page(self, url):
        response = self.get_unmarked(url)
        self.assertEqual(response.status_code, 200, url)
        return response.get_data(as_text=True)

    def with_filters(self, url, query):
        return url + ("&" if "?" in url else "?") + query

    def test_no_notice_without_filters(self):
        for url in self.FILTERABLE + self.OTHERS:
            self.assertNotIn('id="filter-notice"', self.page(url), url)

    def test_filtered_pages_name_the_filters_and_offer_to_clear(self):
        for query, label in (
            ("read=unread", "unread only"),
            ("read=read", "read only"),
            ("fav=yes", "favorites only"),
            ("fav=no", "non-favorites only"),
            ("read=unread&fav=no", "unread only · non-favorites only"),
        ):
            for url in self.FILTERABLE:
                html = self.page(self.with_filters(url, query))
                self.assertIn(f"<span>{label}</span>", html, url)
                self.assertIn('id="clear-filters"', html, url)

    def test_clear_leads_to_the_same_page_without_the_filters(self):
        html = self.page("/search?q=highlight&read=unread&fav=no&page=1")
        href = re.search(r'<a href="([^"]*)"[^>]*id="clear-filters"', html).group(1)
        self.assertEqual(unescape(href), "/search?q=highlight")

    def test_filters_do_not_follow_to_other_pages(self):
        self.page("/?fav=yes&read=read")
        for url in self.FILTERABLE + self.OTHERS:
            self.assertNotIn('id="filter-notice"', self.page(url), url)
        self.assertIn("Highlight with a note", self.page(f"/book/{BOOK_TWO}"))

    def test_only_the_filterable_pages_offer_the_menu(self):
        for url in self.FILTERABLE:
            self.assertIn('id="filter-menu"', self.page(url), url)
        for url in self.OTHERS:
            if url != "/search":
                self.assertNotIn('id="filter-menu"', self.page(url), url)

    def test_menu_shows_the_filters_in_the_address(self):
        html = self.page("/?read=unread&fav=yes")
        self.assertRegex(html, r'name="read" value="unread"[^>]*checked')
        self.assertRegex(html, r'name="fav" value="yes"[^>]*checked')

    def test_searching_again_keeps_the_filters(self):
        html = self.page("/search?q=highlight&fav=yes")
        self.assertIn('<input type="hidden" name="fav" value="yes"', html)

    @mock.patch("app.listing.PAGE_SIZE", 2)
    def test_result_pages_keep_the_filters(self):
        html = self.page("/search?q=highlight&fav=no")
        href = re.search(r'<a href="([^"]*)" rel="next"', html).group(1)
        self.assertIn("fav=no", href)

    def test_book_sort_links_keep_the_filters(self):
        html = self.page(f"/book/{BOOK_ONE}?read=unread")
        links = re.findall(r'href="(/book/[^"]*sort=position[^"]*)"', html)
        self.assertTrue(all("read=unread" in link for link in links))


class TestFavoritesOnly(CapsuleTestCase):
    """The star in the navigation bar narrows what is up for review, and nothing else."""

    def favorite(self, *annotation_ids):
        with app.app_context():
            for annotation_id in annotation_ids:
                toggle_favorite(annotation_id)

    def page(self, url):
        response = self.get_unmarked(url)
        self.assertEqual(response.status_code, 200, url)
        return response.get_data(as_text=True)

    def test_every_page_has_the_toggle_and_shows_whether_it_is_on(self):
        self.assertIn('id="favorites-only" aria-pressed="false"', self.page("/stats"))
        self.favorites_only()
        self.assertIn('id="favorites-only" aria-pressed="true"', self.page("/stats"))

    def test_due_lists_only_favorites(self):
        self.favorite(NOTE_ID)
        self.favorites_only()
        html = self.page("/due")
        self.assertIn("Highlight with a note", html)
        self.assertNotIn("Favorited highlight", html)
        self.assertIn("1 due", html)
        self.assertIn('id="favorites-notice"', html)

    def test_review_session_draws_only_favorites(self):
        self.favorite(NOTE_ID)
        self.favorites_only()
        response = self.client.get("/review")
        self.assertEqual(parse_qs(urlsplit(response.location).query)["ids"], [NOTE_ID])

    def test_flashback_shows_only_favorites(self):
        self.favorites_only()
        html = self.page("/books")
        self.assertNotIn("year ago", html)
        self.assertNotIn("years ago", html)
        self.assertIn('id="favorites-notice"', html)

    def test_turning_it_off_shows_everything_again(self):
        self.favorites_only()
        self.favorites_only(on=False)
        html = self.page("/due")
        self.assertIn("Favorited highlight", html)
        self.assertNotIn('id="favorites-notice"', html)

    def book_list(self, html):
        return re.findall(r'<li data-title="([^"]*)"', html)

    def test_books_page_narrows_flashback_alone(self):
        self.favorite(NOTE_ID)
        self.favorites_only()
        html = self.page("/books")
        self.assertEqual(self.book_list(html), ["book one", "book three", "book two"])
        recent = html.split("Recently Annotated Books")[1].split('id="list"')[0]
        for title in ("Book One", "Book Two", "Book Three"):
            self.assertIn(title, recent)
        self.assertNotIn("years ago", html)
        self.assertIn("<span>flashback showing only favorites</span>", html)
        self.assertIn('id="favorites-off"', html)

    def test_other_items_and_freeform_list_only_favorites(self):
        with app.app_context():
            plain = add_highlight(kind="other", title="Plain collection", text="A plain passage.", notes="")
            loved = add_highlight(kind="other", title="Loved collection", text="A loved passage.", notes="")
        self.favorite(loved)
        self.favorites_only()
        self.assertEqual(
            self.book_list(self.page("/books?show=other")), ["loved collection", "plain collection"]
        )
        html = self.page("/freeform")
        self.assertIn("A loved passage.", html)
        self.assertNotIn("A plain passage.", html)
        self.assertIn('id="favorites-notice"', html)
        # The form still offers every collection to add to.
        self.assertIn('value="Plain collection"', html)

    def test_book_page_notes_and_search_show_only_favorites(self):
        self.favorite(FAVORITE_ID)
        self.favorites_only()
        for url in (f"/book/{BOOK_TWO}", "/search?q=highlight"):
            html = self.page(url)
            self.assertIn("Favorited highlight", html, url)
            self.assertNotIn("Highlight with a note", html, url)
            self.assertIn('id="favorites-notice"', html, url)
        notes = self.page("/highlights_with_notes")
        self.assertNotIn("Highlight with a note", notes)
        self.assertIn('id="favorites-notice"', notes)

    def test_search_says_so_below_the_form_before_anything_is_searched(self):
        self.favorites_only()
        html = self.page("/search")
        self.assertLess(html.index('role="search"'), html.index('id="favorites-notice"'))

    def test_the_star_overrides_the_menus_favorite_filter(self):
        self.favorite(FAVORITE_ID)
        self.favorites_only()
        for url in (f"/book/{BOOK_TWO}?fav=no&read=unread", "/?fav=no&read=unread"):
            html = self.page(url)
            self.assertIn("Favorited highlight", html, url)
            self.assertNotIn("non-favorites only", html, url)
            self.assertIn("<span>unread only</span>", html, url)
            self.assertNotIn('name="fav"', html, url)

    def test_front_page_picks_only_favorites(self):
        self.favorite(FAVORITE_ID)
        self.favorites_only()
        html = self.page("/")
        self.assertIn("Favorited highlight", html)
        self.assertNotIn("Highlight with a note", html)
        self.assertIn('id="favorites-notice"', html)

    def test_other_pages_are_not_narrowed(self):
        self.favorites_only()
        for url in ("/stats", "/favorites", "/archived", "/digest/today"):
            self.assertNotIn('id="favorites-notice"', self.page(url), url)


if __name__ == "__main__":
    unittest.main()
