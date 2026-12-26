"""The context view: extracting book text, finding a highlight in it, and the page."""
import base64
import hashlib
import json
import os
import sqlite3
import tempfile
import re
import unittest
import zipfile
from contextlib import closing
from html import unescape
from unittest import mock
from urllib.parse import parse_qs, urlsplit

from app import app, context, utils
from app.freeform import add_highlight
from tools.extract_context import epub_sections, extract, parse_blocks

PASSWORD = "test-password"

CONTAINER = """<?xml version="1.0"?>
<container version="1.0" xmlns="urn:oasis:names:tc:opendocument:xmlns:container">
  <rootfiles><rootfile full-path="OPS/book.opf" media-type="application/oebps-package+xml"/></rootfiles>
</container>"""

OPF = """<?xml version="1.0"?>
<package xmlns="http://www.idpf.org/2007/opf" version="3.0">
  <manifest>
    <item id="one" href="one.xhtml" media-type="application/xhtml+xml"/>
    <item id="two" href="chapter%20two.xhtml" media-type="application/xhtml+xml"/>
  </manifest>
  <spine><itemref idref="one"/><itemref idref="two"/></spine>
</package>"""


def page(body):
    return ('<?xml version="1.0" encoding="utf-8"?><html xmlns="http://www.w3.org/1999/xhtml">'
            f"<head><title/><style>p {{}}</style></head><body>{body}</body></html>")


ONE = page(
    "<h1>Opening</h1>"
    "<p>The harbour was quiet that morning.</p>"
    "<p>“Nobody keeps a lighthouse,” she said, “for the ships<br/>they can already see.”</p>"
    "<p>The gulls left at noon.</p>"
)
TWO = page(
    '<div><p id="a">A second chapter begins here with the same phrase: keep the lamp lit.</p>'
    "<p>Filler about ropes and tar.</p>"
    "<p>Later someone repeats it, keep the lamp lit, and goes home.</p></div>"
)

# (annot_id, text, spine_index, start_cfi)
HIGHLIGHTS = [
    ("plain", "The harbour was quiet", 0, "/2/4/4/1:0"),
    ("imported", '"Nobody keeps a lighthouse," she said, "for the ships they can already see."', None, None),
    ("second-copy", "keep the lamp lit", 1, "/2/4/2/6/1:25"),
    ("missing", "A sentence which this book does not contain anywhere at all.", 0, "/2/4/4/1:0"),
]


def write_library(folder, highlights=HIGHLIGHTS):
    """A library with one EPUB, like Calibre lays it out."""
    os.makedirs(os.path.join(folder, "Author", "Book"), exist_ok=True)
    epub = os.path.join(folder, "Author", "Book", "Book - Author.epub")
    if not os.path.exists(epub):
        with zipfile.ZipFile(epub, "w") as book:
            book.writestr("META-INF/container.xml", CONTAINER)
            book.writestr("OPS/book.opf", OPF)
            book.writestr("OPS/one.xhtml", ONE)
            book.writestr("OPS/chapter two.xhtml", TWO)
    db_path = os.path.join(folder, "metadata.db")
    if os.path.exists(db_path):
        os.remove(db_path)
    with closing(sqlite3.connect(db_path)) as conn, conn:
        conn.executescript("""
            CREATE TABLE books (id INTEGER PRIMARY KEY, title TEXT, path TEXT);
            CREATE TABLE data (id INTEGER PRIMARY KEY, book INTEGER, format TEXT, name TEXT);
            CREATE TABLE authors (id INTEGER PRIMARY KEY, name TEXT);
            CREATE TABLE books_authors_link (id INTEGER PRIMARY KEY, book INTEGER, author INTEGER);
            CREATE TABLE annotations (id INTEGER PRIMARY KEY, book INTEGER, format TEXT,
                annot_type TEXT, annot_id TEXT, timestamp REAL, annot_data TEXT);
            INSERT INTO books VALUES (1, 'Lighthouse', 'Author/Book');
            INSERT INTO data VALUES (1, 1, 'EPUB', 'Book - Author');
        """)
        for number, (annot_id, text, spine_index, start_cfi) in enumerate(highlights):
            annot = {"highlighted_text": text, "spine_index": spine_index, "start_cfi": start_cfi}
            conn.execute(
                "INSERT INTO annotations (book, format, annot_type, annot_id, timestamp, annot_data)"
                " VALUES (1, 'EPUB', 'highlight', ?, ?, ?)", (annot_id, 1000 + number, json.dumps(annot)))
    return db_path


def query(url):
    return {key: values[0] for key, values in parse_qs(urlsplit(unescape(url)).query).items()}


def text_links(html):
    """Where tapping a highlight's text leads, one per element that can be tapped."""
    return [query(url) for url in re.findall(r'data-context-url="([^"]*)"', html)]


def link(html, element_id):
    return query(re.search(rf'<a[^>]*?href="([^"]*)"[^>]*?id="{element_id}"', html).group(1))


def in_context(annotation_id):
    return f"/focused?book_id=1&annotation_id={annotation_id}&context=1"


def digest(path):
    with open(path, "rb") as f:
        return hashlib.sha256(f.read()).hexdigest()


class TestLocate(unittest.TestCase):
    def test_block_paths_match_calibre_cfi_steps(self):
        blocks = parse_blocks(page("<h1>T</h1>\n<div><p>a <em>b</em> c</p><hr/><p>d<br/>e</p></div>"))
        self.assertEqual(blocks, [["/2/4/2", 1, "T"], ["/2/4/4/2", 0, "a b c"], ["/2/4/4/6", 0, "d\ne"]])

    def test_passage_across_paragraphs_ignores_spacing_and_quote_style(self):
        sections = [(0, parse_blocks(ONE))]
        found = context.locate(sections, "quiet that  morning.\n\n\"Nobody keeps")
        self.assertTrue(found["exact"])
        paragraphs, _, _ = context.excerpt(found)
        marked = [text for p in paragraphs for text, is_marked in p["segments"] if is_marked]
        self.assertEqual(marked, ["quiet that morning.", "“Nobody keeps"])

    def test_position_picks_among_repeats(self):
        sections = [(0, parse_blocks(ONE)), (1, parse_blocks(TWO))]
        first = context.locate(sections, "keep the lamp lit", 1, "/2/4/2/2/1:0")
        second = context.locate(sections, "keep the lamp lit", 1, "/2/4[body]/2/6/1:25")
        self.assertEqual((first["start"][0], second["start"][0]), (0, 2))

    def test_short_passage_without_position_must_be_unique(self):
        sections = [(0, parse_blocks(ONE)), (1, parse_blocks(TWO))]
        self.assertIsNone(context.locate(sections, "the"))
        self.assertIsNotNone(context.locate(sections, "gulls left"))

    def test_changed_middle_is_an_approximate_match(self):
        sections = [(0, parse_blocks(page(
            "<p>Every keeper learns that the lamp matters less than the habit of climbing to it "
            "each evening, whatever the weather is doing outside.</p>")))]
        found = context.locate(
            sections, "Every keeper learns that the lamp matters less than a habit of climbing to it "
            "each evening, whatever the weather is doing outside.")
        self.assertFalse(found["exact"])

    def test_long_blocks_are_trimmed_around_the_passage(self):
        text = "word " * 1000 + "needle in the haystack " + "word " * 1000
        found = context.locate([(0, [["/2/4/2", 0, text]])], "needle in the haystack")
        paragraphs, has_before, has_after = context.excerpt(found, before=100, after=100)
        self.assertLess(sum(len(t) for t, _ in paragraphs[0]["segments"]), 300)
        self.assertTrue(has_before and has_after)


def around(paragraphs):
    """How much text an excerpt has before and after the marked passage."""
    segments = [segment for p in paragraphs for segment in p["segments"]]
    marked = [i for i, (_, is_marked) in enumerate(segments) if is_marked]
    return (sum(len(text) for text, _ in segments[:marked[0]]),
            sum(len(text) for text, _ in segments[marked[-1] + 1:]))


class TestExcerptSize(unittest.TestCase):
    LONG = "word " * 1000 + "needle in the haystack " + "word " * 1000

    def found(self):
        return context.locate([(0, [["/2/4/2", 0, self.LONG]])], "needle in the haystack")

    def test_starts_with_400_characters_on_each_side(self):
        for length in around(context.excerpt(self.found())[0]):
            self.assertTrue(390 <= length <= 403, length)

    def test_each_side_is_sized_on_its_own(self):
        before, after = around(context.excerpt(self.found(), before=800)[0])
        self.assertTrue(790 <= before <= 803, before)
        self.assertLessEqual(after, 403)

    def test_one_step_is_400_characters(self):
        self.assertEqual(context.MORE_CHARS, 400)


class TestExcerptAcrossSections(unittest.TestCase):
    SECTIONS = [
        (0, [["/2/4/2", 0, "End of the first file."]]),
        (2, [["/2/4/2", 0, "Opening of the middle file."], ["/2/4/4", 0, "The needle in the haystack."],
             ["/2/4/6", 0, "Close of the middle file."]]),
        (3, [["/2/4/2", 0, "Start of the last file."]]),
    ]

    def excerpt(self, **sizes):
        sections = [(number, context.pack_blocks(blocks)) for number, blocks in self.SECTIONS]
        return context.excerpt(context.locate(sections, "needle in the haystack", 2), **sizes)

    def test_carries_on_into_the_neighbouring_files_and_marks_where_they_start(self):
        paragraphs, has_before, has_after = self.excerpt()
        texts = ["".join(text for text, _ in p["segments"]) for p in paragraphs]
        self.assertEqual(texts, ["End of the first file.", "Opening of the middle file.",
                                 "The needle in the haystack.", "Close of the middle file.",
                                 "Start of the last file."])
        self.assertEqual([p["new_section"] for p in paragraphs], [False, True, False, False, True])
        self.assertEqual((has_before, has_after), (False, False))

    def test_says_there_is_more_when_only_another_file_is_left(self):
        # The sizes end exactly at the edges of the middle file.
        paragraphs, has_before, has_after = self.excerpt(before=31, after=26)
        self.assertEqual(len(paragraphs), 3)
        self.assertEqual((has_before, has_after), (True, True))


class TestExtractAndView(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.library = os.path.join(tmp.name, "library")
        self.db_path = write_library(self.library)
        self.out = os.path.join(tmp.name, "context.db")

        keys = ("DB_PATH", "STATE_FILE", "DIGEST_FILE", "FREEFORM_DB", "CONTEXT_DB", "SETTINGS_FILE", "AUTH_PASSWORD",
                "RELATED_DB", "LOGIN_FAILURES_FILE")
        saved = {key: app.config[key] for key in keys}
        self.addCleanup(app.config.update, saved)
        app.config.update(
            DB_PATH=self.db_path,
            STATE_FILE=os.path.join(tmp.name, "state.json"),
            DIGEST_FILE=os.path.join(tmp.name, "digests.json"),
            FREEFORM_DB=os.path.join(tmp.name, "freeform.db"),
            CONTEXT_DB=self.out,
            SETTINGS_FILE=os.path.join(tmp.name, "settings.json"),
            RELATED_DB=os.path.join(tmp.name, "related.db"),
            LOGIN_FAILURES_FILE=os.path.join(tmp.name, "login_failures.json"),
            AUTH_PASSWORD=PASSWORD,
            TESTING=True,
        )
        self.client = app.test_client()
        token = base64.b64encode(f"{app.config['AUTH_USERNAME']}:{PASSWORD}".encode()).decode()
        self.client.environ_base["HTTP_AUTHORIZATION"] = f"Basic {token}"

    def extract(self):
        return extract(self.library, self.out, log=lambda line: None)

    def get(self, path):
        response = self.client.get(path)
        return response.status_code, response.get_data(as_text=True)

    def test_spine_positions_survive_extraction(self):
        sections = epub_sections(os.path.join(self.library, "Author", "Book", "Book - Author.epub"))
        self.assertEqual([number for number, _ in sections], [0, 1])

    def test_second_run_leaves_the_file_and_the_library_untouched(self):
        library_before = digest(self.db_path)
        self.assertEqual(self.extract(), (1, 0, []))
        first = digest(self.out)
        self.assertEqual(self.extract(), (0, 1, []))
        self.assertEqual(digest(self.out), first)
        self.assertEqual(digest(self.db_path), library_before)

    def test_book_without_highlights_is_dropped(self):
        self.extract()
        write_library(self.library, highlights=[])
        self.extract()
        with closing(sqlite3.connect(self.out)) as conn:
            self.assertEqual(context.stored_books(conn), set())

    def test_focused_view_in_context_marks_the_passage(self):
        self.extract()
        status, html = self.get(in_context("plain"))
        self.assertEqual(status, 200)
        self.assertRegex(html, r"<mark[^>]*>The harbour was quiet</mark>")
        self.assertIn("The gulls left at noon.", html)
        self.assertIn("1 / 4", html)

    def test_plain_focused_view_offers_the_context(self):
        self.extract()
        _, html = self.get("/focused?book_id=1&annotation_id=plain")
        self.assertNotIn("<mark", html)
        self.assertNotIn("The gulls left at noon.", html)
        self.assertNotIn('id="context-back"', html)
        self.assertEqual(text_links(html), [{"book_id": "1", "annotation_id": "plain", "stay": "1", "context": "1"}])

    def test_tapping_the_marked_passage_hides_the_context(self):
        self.extract()
        _, html = self.get(in_context("plain"))
        self.assertEqual(text_links(html), [{"book_id": "1", "annotation_id": "plain", "stay": "1"}])
        self.assertIn('id="context-back"', html)

    def test_arrows_keep_the_context_open(self):
        self.extract()
        # In book order "imported", which has no position, comes after the others.
        _, html = self.get(in_context("second-copy"))
        self.assertEqual(link(html, "next-link"),
                         {"book_id": "1", "annotation_id": "imported", "stay": "1", "context": "1", "moved": "1"})
        self.assertEqual(link(html, "prev-link"),
                         {"book_id": "1", "annotation_id": "missing", "stay": "1", "context": "1", "moved": "1"})
        _, html = self.get("/focused?book_id=1&annotation_id=second-copy")
        self.assertNotIn("context", link(html, "next-link"))

    def test_show_earlier_and_later_each_widen_their_own_side(self):
        self.extract()
        here = {"book_id": "1", "annotation_id": "second-copy", "stay": "1", "context": "1"}
        earlier, later = "Filler about ropes and tar.", "goes home."
        short = {"context_chars": (1, 1, 5000), "context_more_chars": (200, 1, 5000)}
        with mock.patch.dict(utils.NUMBER_SETTINGS, short):
            url = "/focused?book_id=1&annotation_id=imported&context=1"
            _, html = self.get(url)
            self.assertNotIn("The gulls left at noon.", html)
            self.assertEqual(link(html, "context-earlier"), {**here, "annotation_id": "imported", "earlier": "1"})
            _, html = self.get(url + "&earlier=1")
            self.assertIn("Nobody keeps a lighthouse", html)
            _, html = self.get(in_context("plain"))
            self.assertIn('id="context-earlier"', html)  # the heading is still to come
            _, html = self.get(in_context("plain") + "&earlier=1")
            self.assertIn("Opening", html)
            self.assertNotIn('id="context-earlier"', html)  # the book starts here
            _, html = self.get(in_context("plain"))
            self.assertEqual(link(html, "context-later"), {**here, "annotation_id": "plain", "later": "1"})
            _, html = self.get(in_context("plain") + "&later=1")
            self.assertIn("The gulls left at noon.", html)
            self.assertNotIn(later, html)
            _, html = self.get(in_context("second-copy") + "&earlier=1")
            self.assertIn(earlier, html)
            self.assertEqual(link(html, "context-earlier"), {**here, "earlier": "2"})
            self.assertEqual(link(html, "context-later"), {**here, "earlier": "1", "later": "1"})
            _, html = self.get(in_context("second-copy") + "&later=1")
            self.assertIn(later, html)
            self.assertNotIn('id="context-later"', html)  # the book ends here

    def test_highlight_without_position_is_found_by_text(self):
        self.extract()
        status, html = self.get(in_context("imported"))
        self.assertEqual(status, 200)
        self.assertIn("<mark", html)

    def test_passage_not_in_the_book_says_so_and_shows_the_highlight(self):
        self.extract()
        status, html = self.get(in_context("missing"))
        self.assertEqual(status, 200)
        self.assertIn("Couldn&#39;t find this passage", html)
        self.assertIn("does not contain anywhere", html)

    def test_before_extraction_cards_do_not_link_and_page_explains(self):
        _, card = self.get("/focused?annotation_id=plain")
        self.assertNotIn("data-context-url", card)
        status, html = self.get(in_context("plain"))
        self.assertEqual(status, 200)
        self.assertIn("extracted yet", html)

    def test_cards_in_lists_open_focused_view_in_context(self):
        self.extract()
        _, html = self.get("/book/1")
        self.assertIn({"book_id": "1", "annotation_id": "plain", "context": "1"}, text_links(html))

    def test_archived_card_opens_in_context_among_archived(self):
        self.extract()
        with self.client.session_transaction() as session:
            session["csrf_token"] = "token"
        self.client.post("/toggle_archived/plain", headers={"X-CSRFToken": "token"})
        _, html = self.get("/archived")
        self.assertEqual(text_links(html),
                         [{"book_id": "1", "annotation_id": "plain", "context": "1", "archived": "1"}])

    def test_freeform_highlight_has_no_context(self):
        with app.app_context():
            highlight_id = add_highlight("book", "Paper book", "Copied from paper")
        status, html = self.get(f"/focused?annotation_id={highlight_id}&context=1")
        self.assertEqual(status, 200)
        self.assertIn("only available for highlights from books in your Calibre library", html)
        self.assertIn("Copied from paper", html)

    def test_context_needs_a_login(self):
        self.assertEqual(app.test_client().get(in_context("plain")).status_code, 401)


if __name__ == "__main__":
    unittest.main()
