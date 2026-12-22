"""Book pages, the order of a book, and reading rows from Calibre."""
import unittest
import json
import os
import re
import sqlite3
from contextlib import contextmanager
from html import unescape
from urllib.parse import parse_qs, urlsplit

from app import app
from app.freeform import add_highlight
from app.models.books import get_books_with_annotations
from app.utils import add_tags
from tests.helpers import (
    BOOK_ONE,
    BOOK_THREE,
    BOOK_TWO,
    CapsuleTestCase,
    NOTE_ID,
    _annot_data,
    create_database,
    database_at,
)


class TestBookPageAuthors(CapsuleTestCase):
    def authors_line(self, book_id):
        response = self.client.get(f"/book/{book_id}")
        self.assertEqual(response.status_code, 200)
        found = re.search(r"</h1>\s*<p[^>]*data-book-authors[^>]*>(.*?)</p>", response.get_data(as_text=True), re.S)
        return found and unescape(found.group(1)).strip()

    def test_authors_are_under_the_title(self):
        self.assertEqual(self.authors_line(BOOK_TWO), "Örkény Example & Sample, Jr.")

    def test_no_line_for_a_book_without_an_author(self):
        self.assertIsNone(self.authors_line(BOOK_THREE))

    def test_no_line_for_an_other_collection(self):
        with app.app_context():
            add_highlight("other", "Clippings", "A saved line")
            book_id = next(b["book_id"] for b in get_books_with_annotations() if b["kind"] == "other")
        self.assertIsNone(self.authors_line(book_id))

    AUTHORS = "Örkény Example & Sample, Jr."

    def lines(self, url):
        """The author lines shown on a page."""
        response = self.client.get(url)
        self.assertEqual(response.status_code, 200)
        found = re.findall(r"<(p|span)[^>]*data-book-authors[^>]*>(.*?)</\1>", response.get_data(as_text=True), re.S)
        return [unescape(text).strip() for _, text in found]

    def post(self, url, **data):
        response = self.client.post(url, headers=self.csrf_headers(), data=data)
        self.assertLess(response.status_code, 400)

    def test_books_list_names_authors_where_there_are_any(self):
        # Book One, Book Two, and nothing for Book Three.
        self.assertEqual(self.lines("/books"), ["Ada Writer", self.AUTHORS])

    def test_focused_view_names_the_authors(self):
        self.assertEqual(self.lines(f"/focused?annotation_id={NOTE_ID}"), [self.AUTHORS])
        self.assertEqual(self.lines(f"/focused?annotation_id={NOTE_ID}&context=1"), [self.AUTHORS])

    def test_cards_elsewhere_do_not(self):
        self.assertEqual(self.lines("/search?q=a+note"), [])

    def test_favorites_and_archived_headings_name_the_authors(self):
        self.post(f"/toggle_favorite/{NOTE_ID}")
        self.assertEqual(self.lines("/favorites"), [self.AUTHORS])
        self.post(f"/toggle_archived/{NOTE_ID}")
        self.assertEqual(self.lines("/archived"), [self.AUTHORS])

    def test_notes_heading_names_the_authors(self):
        self.assertEqual(self.lines("/highlights_with_notes"), [self.AUTHORS])

    def test_tag_heading_names_the_authors(self):
        with app.app_context():
            add_tags(NOTE_ID, ["theme"])
        self.assertEqual(self.lines("/tag?name=theme"), [self.AUTHORS])


class TestHighlightWithoutPosition(CapsuleTestCase):
    """Imported highlights have no spine_index or CFI, so there is nothing to open."""

    def test_pages_render_without_a_viewer_link(self):
        path = os.path.join(self._tmpdir.name, "positionless.db")
        create_database(path, with_rows=False)
        with sqlite3.connect(path) as conn:
            conn.execute(
                "INSERT INTO annotations (annot_id, book, timestamp, annot_data) VALUES (?, ?, ?, ?)",
                ("imported", BOOK_ONE, 1.0, json.dumps({"highlighted_text": "No position here"})),
            )
        with database_at(path):
            for url in ("/", f"/book/{BOOK_ONE}", "/focused", "/search?q=position", "/due", "/digest/today"):
                response = self.get_unmarked(url)
                self.assertEqual(response.status_code, 200, url)
                self.assertIn(b"No position here", response.data, url)
                self.assertNotIn(b"calibre://", response.data, url)


class TestBookPositionOrder(CapsuleTestCase):
    """A book page can list highlights as they come in the book, under chapter headings."""

    # (id, spine_index, start_cfi, chapter titles), in the order the highlights were made.
    MADE = [
        ("late", 10, "/4/2/1:0", ["Part Two", "Ending"]),
        ("tenth-char", 2, "/4/2/1:10", ["Opening"]),
        ("imported", None, None, None),
        ("tenth-node", 2, "/4/10/1:0", ["Middle"]),
        ("ninth-char", 2, "/4/2[id10]/1:9", ["Opening"]),
        ("imported-later", None, None, None),
    ]
    IN_BOOK = ["ninth-char", "tenth-char", "tenth-node", "late", "imported", "imported-later"]

    @contextmanager
    def book_of(self, highlights):
        path = os.path.join(self._tmpdir.name, "positions.db")
        if os.path.exists(path):
            os.remove(path)
        create_database(path, with_rows=False)
        with sqlite3.connect(path) as conn:
            for made, (name, spine_index, start_cfi, chapter) in enumerate(highlights):
                data = {"highlighted_text": f"Passage {name}."}
                if spine_index is not None:
                    data.update(spine_index=spine_index, start_cfi=start_cfi)
                if chapter is not None:
                    data["toc_family_titles"] = chapter
                conn.execute(
                    "INSERT INTO annotations (annot_id, book, timestamp, annot_data) VALUES (?, ?, ?, ?)",
                    (name, BOOK_ONE, 1000.0 + made, json.dumps(data)),
                )
        with database_at(path):
            yield

    def page(self, query="?sort=position"):
        response = self.get_unmarked(f"/book/{BOOK_ONE}{query}")
        self.assertEqual(response.status_code, 200)
        return response.get_data(as_text=True)

    def shown(self, page):
        """Headings and highlights in the order they appear."""
        found = re.findall(r"<h2[^>]*data-chapter-heading[^>]*>(.*?)</h2>|Passage ([\w-]+)\.", page, re.S)
        return [f"# {heading.strip()}" if heading else name for heading, name in found]

    def test_default_order_is_when_the_highlights_were_made(self):
        with self.book_of(self.MADE):
            self.assertEqual(self.shown(self.page("")), [name for name, *_ in self.MADE])
            self.assertEqual(self.shown(self.page("?sort=nonsense")), [name for name, *_ in self.MADE])

    def test_position_order_reads_numbers_as_numbers_under_chapter_headings(self):
        with self.book_of(self.MADE):
            self.assertEqual(self.shown(self.page()), [
                "# Opening", "ninth-char", "tenth-char",
                "# Middle", "tenth-node",
                "# Part Two Ending", "late",
                "# No position in the book", "imported", "imported-later",
            ])

    def test_highlights_outside_any_chapter_are_not_left_under_the_previous_one(self):
        with self.book_of([("in", 1, "/4/2/1:0", ["Opening"]), ("out", 2, "/4/2/1:0", None)]):
            self.assertEqual(self.shown(self.page()), ["# Opening", "in", "# No chapter", "out"])

    def test_book_without_chapter_titles_has_no_headings(self):
        with self.book_of([("b", 2, "/4/2/1:0", None), ("a", 1, "/4/2/1:0", None)]):
            self.assertEqual(self.shown(self.page()), ["a", "b"])

    def test_switch_links_both_orders_and_marks_the_current_one(self):
        with self.book_of(self.MADE):
            for query, current in (("", f"/book/{BOOK_ONE}"), ("?sort=position", f"/book/{BOOK_ONE}?sort=position")):
                switch = re.search(r'<div id="book-sort".*?</div>', self.page(query), re.S).group(0)
                self.assertEqual(
                    re.findall(r'href="([^"]+)"', switch),
                    [f"/book/{BOOK_ONE}", f"/book/{BOOK_ONE}?sort=position"],
                )
                marked = re.findall(r'<a [^>]*aria-current="true"[^>]*>', switch)
                self.assertEqual([re.search(r'href="([^"]+)"', a).group(1) for a in marked], [current])

    def test_nothing_to_sort_by_offers_no_switch(self):
        with self.book_of([("first", None, None, None), ("second", None, None, None)]):
            page = self.page()
            self.assertNotIn('id="book-sort"', page)
            self.assertEqual(self.shown(page), ["first", "second"])

    def test_filtered_and_archived_highlights_stay_out_along_with_their_headings(self):
        with open(self.state_path, "w") as f:
            json.dump({
                "tenth-node": {"favorite": False, "last_read": None, "archived": True},
                "late": {"favorite": True, "last_read": None},
                "ninth-char": {"favorite": True, "last_read": None},
            }, f)
        with self.book_of(self.MADE):
            self.assertEqual(self.shown(self.page("?sort=position&fav=yes")), [
                "# Opening", "ninth-char", "# Part Two Ending", "late",
            ])

    def focused(self, query):
        """The highlight on screen, its place in the list, and where the arrows lead."""
        page = self.get_unmarked(f"/focused?{query}").get_data(as_text=True)
        arrows = [
            parse_qs(urlsplit(unescape(re.search(rf'<a[^>]*?href="([^"]*)"[^>]*?id="{name}-link"', page).group(1))).query)
            ["annotation_id"][0]
            for name in ("first", "prev", "next", "last")
        ]
        # The card comes first on the page; related highlights can follow.
        shown = re.search(r"Passage ([\w-]+)\.", page).group(1)
        return shown, " / ".join(re.search(r"<span>(\d+) / (\d+)</span>", page).groups()), arrows

    def test_focused_view_of_a_book_steps_in_book_order(self):
        with self.book_of(self.MADE):
            self.assertEqual(
                self.focused(f"book_id={BOOK_ONE}"),
                ("ninth-char", "1 / 6", ["ninth-char", "ninth-char", "tenth-char", "imported-later"]),
            )
            self.assertEqual(
                self.focused(f"book_id={BOOK_ONE}&annotation_id=tenth-node"),
                ("tenth-node", "3 / 6", ["ninth-char", "tenth-char", "late", "imported-later"]),
            )
            walked = [self.focused(f"book_id={BOOK_ONE}&index={i}")[0] for i in range(6)]
            self.assertEqual(walked, self.IN_BOOK)

    def test_focused_view_puts_a_left_out_highlight_at_its_place_in_the_book(self):
        with open(self.state_path, "w") as f:
            json.dump({name: {"favorite": False, "last_read": None, "archived": True}
                       for name in ("tenth-node", "tenth-char", "imported")}, f)
        with self.book_of(self.MADE):
            for name, place, before, after in (
                ("tenth-node", "2 / 4", "ninth-char", "late"),
                ("imported", "3 / 4", "late", "imported-later"),
            ):
                shown, at, arrows = self.focused(f"book_id={BOOK_ONE}&annotation_id={name}")
                self.assertEqual((shown, at, arrows[1:3]), (name, place, [before, after]))

    def test_archived_focused_view_of_a_book_steps_in_book_order(self):
        with open(self.state_path, "w") as f:
            json.dump({name: {"favorite": False, "last_read": None, "archived": True}
                       for name in ("late", "tenth-char", "imported")}, f)
        with self.book_of(self.MADE):
            walked = [self.focused(f"book_id={BOOK_ONE}&archived=1&index={i}")[0] for i in range(3)]
            self.assertEqual(walked, ["tenth-char", "late", "imported"])

    def test_focused_view_of_all_books_stays_newest_first(self):
        with self.book_of(self.MADE):
            walked = [self.focused(f"index={i}")[0] for i in range(6)]
            self.assertEqual(walked, [name for name, *_ in reversed(self.MADE)])


class TestDeletedRowsFromOtherUsers(CapsuleTestCase):
    """Calibre keeps a row per user, and a deletion leaves a row without text under the
    highlight's annot_id, next to another user's copy that still has it."""

    def test_cards_show_the_text_of_the_surviving_copy(self):
        path = os.path.join(self._tmpdir.name, "tombstone.db")
        create_database(path, with_rows=False)
        with sqlite3.connect(path) as conn:
            conn.executemany(
                "INSERT INTO annotations (id, annot_id, book, timestamp, annot_data) VALUES (?, ?, ?, ?, ?)",
                [
                    (1, "both", BOOK_ONE, 1.0, _annot_data("Still in the desktop viewer")),
                    (2, "both", BOOK_ONE, 2.0, json.dumps({"removed": True, "type": "highlight", "uuid": "both"})),
                ],
            )
        with database_at(path):
            # These two load their cards by id, unlike the book and search pages.
            for url in ("/due", "/digest/today"):
                response = self.get_unmarked(url)
                self.assertIn(b"Still in the desktop viewer", response.data, url)


if __name__ == "__main__":
    unittest.main()
