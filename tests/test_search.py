"""Search, and the filter on the books page."""
import unittest
import re
import contextlib
import sqlite3
import unicodedata
from html import unescape
from unittest import mock
from urllib.parse import parse_qs, urlsplit

from app import app
from app.freeform import add_highlight
from app.utils import split_matches, toggle_favorite, update_last_read
from tests.helpers import BOOK_THREE, CapsuleTestCase, FAVORITE_ID, THIRD_BOOK_ID


class TestSearch(CapsuleTestCase):
    def search(self, **params):
        return self.get_unmarked("/search", query_string=params).get_data(as_text=True)

    def add_accented_highlight(self):
        with app.app_context():
            add_highlight("book", "Tóték és Łódź", "Az Őrnagy és a margóvágó", notes="Gyönyörű jegyzet")

    def marked_words(self, url, **kwargs):
        page = self.client.get(url, **kwargs).get_data(as_text=True)
        return re.findall(r"<mark[^>]*>(.*?)</mark>", page)

    def add_freeform(self, text, notes=None):
        with app.app_context():
            return add_highlight("other", "Scraps", text, notes=notes)

    def test_search_route_matches_highlights_case_insensitively(self):
        response = self.get_unmarked("/search?q=THIRD+BOOK")
        self.assertEqual(response.status_code, 200)
        self.assertIn(b"Third book highlight", response.data)
        self.assertIn(b"1 result", response.data)
        self.assertNotIn(b"Favorited highlight", response.data)

    def test_search_route_matches_notes(self):
        response = self.get_unmarked("/search?q=a+note")
        self.assertEqual(response.status_code, 200)
        self.assertIn(b"Highlight with a note", response.data)

    def test_search_route_without_query_shows_form_only(self):
        response = self.get_unmarked("/search")
        self.assertEqual(response.status_code, 200)
        self.assertIn(b'name="q"', response.data)
        self.assertNotIn(b"result", response.data)

    def test_search_route_no_match_message(self):
        response = self.get_unmarked("/search?q=zzznothing")
        self.assertIn(b"No highlights or notes match that search.", response.data)

    def test_search_wildcards_are_literal(self):
        response = self.get_unmarked("/search?q=%25")  # a bare "%"
        self.assertEqual(response.status_code, 200)
        self.assertIn(b"0 results", response.data)

    def test_search_book_filter_limits_results(self):
        response = self.get_unmarked("/search?q=highlight&book=Book+Two")
        self.assertEqual(response.status_code, 200)
        self.assertIn(b"Favorited highlight", response.data)
        self.assertIn(b"Highlight with a note", response.data)
        self.assertNotIn(b"Third book highlight", response.data)
        self.assertIn(b"2 results", response.data)

    def test_search_book_title_match_ignores_case(self):
        response = self.get_unmarked("/search?book=book+three")
        self.assertIn(b"Third book highlight", response.data)
        self.assertNotIn(b"Favorited highlight", response.data)

    def test_search_book_alone_lists_its_highlights(self):
        response = self.get_unmarked("/search?book=Book+Two")
        self.assertIn(b"Favorited highlight", response.data)
        self.assertIn(b"Highlight with a note", response.data)
        self.assertNotIn(b"Third book highlight", response.data)

    def test_search_unknown_book_shows_message(self):
        response = self.get_unmarked("/search?q=highlight&book=Nowhere")
        self.assertIn(b'No book or author matching "Nowhere"', response.data)
        self.assertNotIn(b"Favorited highlight", response.data)

    def test_search_page_lists_books_for_autocomplete(self):
        response = self.get_unmarked("/search")
        self.assertIn(b'<option value="Book Two" data-also=', response.data)
        self.assertIn(b'<option value="Book Three" data-also=', response.data)

    def test_search_read_filter_applies(self):
        with app.app_context():
            update_last_read(THIRD_BOOK_ID)
        response = self.get_unmarked("/search?q=highlight&read=read")
        self.assertIn(b"Third book highlight", response.data)
        self.assertNotIn(b"Favorited highlight", response.data)

    def test_search_ignores_author_names_by_default(self):
        response = self.get_unmarked("/search?q=ada+writer")
        self.assertIn(b"No highlights or notes match that search.", response.data)
        self.assertNotIn(b"checked", response.data.split(b'id="search-authors"')[1].split(b">")[0])

    def test_search_authors_option_matches_the_books_author(self):
        response = self.get_unmarked("/search?q=ada+writer&authors=1")
        self.assertIn(b"3 results", response.data)
        self.assertIn(b"Flashback one year ago", response.data)
        self.assertNotIn(b"Favorited highlight", response.data)
        self.assertIn(b"checked", response.data.split(b'id="search-authors"')[1].split(b">")[0])

    def test_search_authors_option_still_matches_text_and_notes(self):
        response = self.get_unmarked("/search?q=a+note&authors=1")
        self.assertIn(b"Highlight with a note", response.data)
        self.assertIn(b"1 result ", response.data)

    def test_search_authors_match_ignores_case_beyond_ascii(self):
        response = self.get_unmarked("/search", query_string={"q": "örkény", "authors": "1"})
        self.assertIn(b"2 results", response.data)
        self.assertIn(b"Favorited highlight", response.data)

    def test_search_authors_option_respects_book_filter(self):
        response = self.get_unmarked("/search?q=ada&authors=1&book=Book+Two")
        self.assertIn(b"No highlights or notes match that search.", response.data)

    def test_books_page_list_items_carry_authors_for_the_filter(self):
        page = self.client.get("/books").get_data(as_text=True)
        self.assertIn('data-author="ada writer"', page)
        self.assertIn('data-author="örkény example &amp; sample, jr."', page)
        self.assertIn('data-author=""', page)
        self.assertIn('placeholder="Search books or authors"', page)

    def test_search_matches_accented_text_whatever_the_case_or_accents(self):
        self.add_accented_highlight()
        for query in ("őrnagy", "ŐRNAGY", "ornagy", "Orna", "margovago"):
            with self.subTest(query=query):
                self.assertIn("margóvágó", self.search(q=query))

    def test_search_matches_accented_notes_without_accents(self):
        self.add_accented_highlight()
        self.assertIn("margóvágó", self.search(q="gyonyoru"))

    def test_search_with_accents_finds_unaccented_text(self):
        self.assertIn("Third book highlight", self.search(q="thírd bóók"))

    def test_search_authors_match_without_accents(self):
        page = self.search(q="Orkeny", authors="1")
        self.assertIn("2 results", page)
        self.assertIn("Favorited highlight", page)

    def test_search_book_title_matches_without_accents(self):
        self.add_accented_highlight()
        # "Ł" has no accent to strip off in Unicode, so it needs its own handling.
        page = self.search(book="totek es lodz")
        self.assertIn("margóvágó", page)
        self.assertNotIn("Third book highlight", page)

    def test_search_prefers_the_exact_book_title_over_an_accent_free_match(self):
        with app.app_context():
            add_highlight("book", "Resume", "about going on")
            add_highlight("book", "Résumé", "about a career")
        page = self.search(book="Résumé")
        self.assertIn("about a career", page)
        self.assertNotIn("about going on", page)

    def test_search_book_field_takes_part_of_a_title_without_accents(self):
        with app.app_context():
            add_highlight("book", "Feldmár András: Életunalom", "about boredom")
            add_highlight("book", "Feldmár András: Szabadság", "about freedom")
            add_highlight("book", "Physical Book", "about paper")
        page = self.search(book="feldmar")
        self.assertIn("about boredom", page)
        self.assertIn("about freedom", page)
        self.assertNotIn("about paper", page)

    def test_search_book_field_takes_an_author_without_accents(self):
        with contextlib.closing(sqlite3.connect(self.db_path)) as conn, conn:
            links = conn.execute("SELECT book, author FROM books_authors_link WHERE book = ?", (BOOK_THREE,)).fetchall()
            conn.execute("INSERT INTO authors (id, name) VALUES (99, 'Feldmár András')")
            conn.execute("DELETE FROM books_authors_link WHERE book = ?", (BOOK_THREE,))
            conn.execute("INSERT INTO books_authors_link (book, author) VALUES (?, 99)", (BOOK_THREE,))

        def restore():
            with contextlib.closing(sqlite3.connect(self.db_path)) as conn, conn:
                conn.execute("DELETE FROM books_authors_link WHERE book = ?", (BOOK_THREE,))
                conn.executemany("INSERT INTO books_authors_link (book, author) VALUES (?, ?)", links)
                conn.execute("DELETE FROM authors WHERE id = 99")

        self.addCleanup(restore)
        page = self.search(book="feldmar andras")
        self.assertIn("Third book highlight", page)
        self.assertNotIn("Favorited highlight", page)

    def test_search_matches_accents_stored_as_separate_characters(self):
        # Some books store an accent as its own character after the letter.
        with app.app_context():
            add_highlight("book", "Physical Book", unicodedata.normalize("NFD", "Egy régi történet"))
        for query in ("régi történet", "regi tortenet"):
            with self.subTest(query=query):
                self.assertIn("1 result ", self.search(q=query))

    def test_search_keeps_marks_that_make_a_different_letter(self):
        with app.app_context():
            add_highlight("book", "Physical Book", "がらす")
        self.assertIn("1 result ", self.search(q="がら"))
        self.assertIn("0 results", self.search(q="から"))

    def test_search_applies_filters(self):
        with app.app_context():
            toggle_favorite(FAVORITE_ID)
        response = self.get_unmarked("/search?q=highlight&fav=yes")
        self.assertIn(b"Favorited highlight", response.data)
        self.assertNotIn(b"Third book highlight", response.data)

    def test_search_marks_the_matched_words_keeping_their_case(self):
        self.assertEqual(
            sorted(self.marked_words("/search?q=HIGHLIGHT")),
            ["Highlight", "highlight", "highlight"],
        )

    def test_search_marks_part_of_a_word_without_adding_spaces(self):
        page = self.client.get("/search?q=ird+boo").get_data(as_text=True)
        self.assertRegex(page, r"Th<mark[^>]*>ird boo</mark>k highlight")

    def test_search_marks_matches_in_notes(self):
        self.assertEqual(self.marked_words("/search?q=a+note"), ["a note", "A note"])

    def test_search_marking_escapes_highlight_text(self):
        self.add_freeform("x <b>bold</b> & co")
        page = self.client.get("/search", query_string={"q": "<b>"}).get_data(as_text=True)
        self.assertNotIn("<b>bold", page)
        self.assertEqual(self.marked_words("/search", query_string={"q": "<b>"}), ["&lt;b&gt;"])

    def test_search_marks_words_found_without_their_accents(self):
        self.add_freeform("Örkény and örkény")
        self.assertEqual(self.marked_words("/search?q=ORKENY"), ["Örkény", "örkény"])

    def test_marks_cover_the_text_as_written_when_folding_changes_its_length(self):
        for text, term, marked in (
            ("Die Straße.", "strasse", ["Straße"]),
            ("Straße", "s", ["S", "ß"]),                     # one mark though "ß" holds two
            ("Cafe\u0301 au lait", "cafe", ["Cafe\u0301"]),  # the accent is a character of its own
            ("In Łódź now", "lodz", ["Łódź"]),
            ("Plain text", "\u0301", []),                   # a term that folds to nothing
        ):
            with self.subTest(text=text, term=term):
                pieces = split_matches(text, term)
                self.assertEqual([piece for piece, is_match in pieces if is_match], marked)
                self.assertEqual("".join(piece for piece, _ in pieces), text)

    def test_search_without_a_term_marks_nothing(self):
        self.assertEqual(self.marked_words("/search?book=Book+Two"), [])

    @mock.patch("app.listing.PAGE_SIZE", 2)
    def test_search_results_are_split_into_pages(self):
        first = self.get_unmarked("/search?q=highlight").get_data(as_text=True)
        self.assertIn("3 results", first)
        self.assertIn("Page 1 of 2", first)
        self.assertEqual(first.count('data-context-url') + first.count('toggleChapterName'), 2)
        self.assertNotIn("Third book", first)
        second = self.get_unmarked("/search?q=highlight&page=2").get_data(as_text=True)
        self.assertIn("3 results", second)
        self.assertIn("Third book", second)
        self.assertNotIn("Favorited highlight", second)

    @mock.patch("app.listing.PAGE_SIZE", 2)
    def test_search_page_links_keep_the_search(self):
        def links(page_number):
            page = self.client.get(
                f"/search?q=a&book=Book+One&authors=1&page={page_number}"
            ).get_data(as_text=True)
            return {
                rel: parse_qs(urlsplit(unescape(href)).query)
                for href, rel in re.findall(r'<a href="([^"]*)" rel="(prev|next)"', page)
            }

        search = {"q": ["a"], "book": ["Book One"], "authors": ["1"]}
        self.assertEqual(links(1), {"next": {**search, "page": ["2"]}})
        self.assertEqual(links(2), {"prev": {**search, "page": ["1"]}})

    @mock.patch("app.listing.PAGE_SIZE", 2)
    def test_search_page_out_of_range_shows_the_nearest_page(self):
        for given, shown in (("99", 2), ("0", 1), ("-3", 1), ("abc", 1)):
            with self.subTest(page=given):
                response = self.client.get(f"/search?q=highlight&page={given}")
                self.assertIn(f"Page {shown} of 2".encode(), response.data)

    @mock.patch("app.listing.PAGE_SIZE", 2)
    def test_search_filters_apply_before_paging(self):
        with app.app_context():
            update_last_read(FAVORITE_ID)
        response = self.get_unmarked("/search?q=highlight&read=unread")
        self.assertIn(b"2 results", response.data)
        self.assertIn(b"Third book", response.data)
        self.assertNotIn(b"Page 1 of", response.data)

    def test_search_results_that_fit_one_page_have_no_page_links(self):
        response = self.client.get("/search?q=highlight")
        self.assertNotIn(b"Page 1 of", response.data)
        self.assertNotIn(b'rel="next"', response.data)


if __name__ == "__main__":
    unittest.main()
