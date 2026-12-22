import hashlib
import base64
from collections import Counter
import contextlib
import importlib.util
import json
import os
import re
import time
from zoneinfo import ZoneInfo
import sqlite3
import tempfile
import threading
import unicodedata
import unittest
from contextlib import contextmanager
from datetime import datetime, timedelta
from html import unescape
from unittest import mock
from urllib.parse import parse_qs, urlsplit

from pywebpush import WebPushException

from app import app, models, utils
from app.freeform import add_highlight
from app.push import get_subscription, public_key, send_digest_if_due
from app.models import (
    get_random_annotations,
    get_books_with_annotations,
    get_book_annotations,
    get_favorited_annotations,
    get_focus_sequence,
    get_db_connection,
    get_recent_books,
    get_flashback_annotations,
    years_before,
    review_weight,
    get_review_stats,
    get_due_annotations,
    get_freeform_annotations,
    get_digest_annotations,
    get_or_create_digest,
    _weighted_pick_ids,
)
from app.seed import apply_seed
from app.review import (
    MAX_INTERVAL_DAYS,
    MIN_WEIGHT,
    UNREAD_WEIGHT,
    default_interval_days,
    next_interval_days,
)
from app.utils import add_tags, digest_today, exact_time, is_favorite, load_digests, load_state, read_count, time_ago, to_datetime, toggle_archived, toggle_favorite, update_last_read, split_matches, all_tags
import random

def _uid(row_id):
    """The fixture's annot_id for a row. Highlights are known to the app by this."""
    return f"hl-{row_id}"


# Fixture library (mirrors the Calibre tables the app queries).
BOOK_ONE, BOOK_TWO, BOOK_THREE = 1, 2, 3
FLASHBACK_IDS = tuple(map(_uid, (1, 2, 3))) # one highlight per flashback year, all in BOOK_ONE
NOTE_ID = _uid(4)              # has a note, BOOK_TWO
FAVORITE_ID = _uid(5)          # the only highlight favorited in some tests
THIRD_BOOK_ID = _uid(6)
EMPTY_TEXT_ID = _uid(7)        # highlighted_text is '' and must never appear

SCHEMA = """
CREATE TABLE books (id INTEGER PRIMARY KEY, title TEXT NOT NULL);
CREATE TABLE authors (id INTEGER PRIMARY KEY, name TEXT NOT NULL);
CREATE TABLE books_authors_link (id INTEGER PRIMARY KEY, book INTEGER NOT NULL, author INTEGER NOT NULL);
CREATE TABLE annotations (
    id INTEGER PRIMARY KEY,
    book INTEGER NOT NULL REFERENCES books(id),
    annot_id TEXT NOT NULL,
    format TEXT NOT NULL DEFAULT 'EPUB',
    timestamp REAL NOT NULL,
    annot_data TEXT NOT NULL
);
"""


def _annot_data(text, notes=None):
    return json.dumps({
        "highlighted_text": text,
        "notes": notes,
        "spine_index": 1,
        "start_cfi": "/4/2/1:0",
        "toc_family_titles": ["Chapter"],
    })


def create_database(path, with_rows=True):
    now = datetime.now()

    def days_ago(days):
        return (now - timedelta(days=days)).timestamp()

    conn = sqlite3.connect(path)
    conn.executescript(SCHEMA)
    conn.executemany(
        "INSERT INTO books (id, title) VALUES (?, ?)",
        [(BOOK_ONE, "Book One"), (BOOK_TWO, "Book Two"), (BOOK_THREE, "Book Three")],
    )
    # Calibre stores a comma inside an author's name as '|'. Book Three has no author.
    conn.executemany(
        "INSERT INTO authors (id, name) VALUES (?, ?)",
        [(1, "Ada Writer"), (2, "Örkény Example"), (3, "Sample| Jr.")],
    )
    conn.executemany(
        "INSERT INTO books_authors_link (book, author) VALUES (?, ?)",
        [(BOOK_ONE, 1), (BOOK_TWO, 2), (BOOK_TWO, 3)],
    )
    if with_rows:
        rows = [
            (1, BOOK_ONE, days_ago(365), _annot_data("Flashback one year ago")),
            (2, BOOK_ONE, days_ago(365 * 2), _annot_data("Flashback two years ago")),
            (3, BOOK_ONE, days_ago(365 * 3), _annot_data("Flashback three years ago")),
            (4, BOOK_TWO, days_ago(10), _annot_data("Highlight with a note", notes="A note")),
            (5, BOOK_TWO, days_ago(5), _annot_data("Favorited highlight")),
            (6, BOOK_THREE, days_ago(20), _annot_data("Third book highlight")),
            (7, BOOK_THREE, days_ago(1), _annot_data("")),
        ]
        conn.executemany(
            "INSERT INTO annotations (id, annot_id, book, timestamp, annot_data) VALUES (?, ?, ?, ?, ?)",
            [(row_id, _uid(row_id), *rest) for row_id, *rest in rows],
        )
    conn.commit()
    conn.close()


@contextmanager
def database_at(path):
    saved = app.config["DB_PATH"]
    app.config["DB_PATH"] = path
    try:
        yield
    finally:
        app.config["DB_PATH"] = saved


TEST_PASSWORD = "test-password"


def basic_auth_header(username, password):
    token = base64.b64encode(f"{username}:{password}".encode()).decode()
    return f"Basic {token}"


def shown_date(*args):
    """to_datetime as a page would render it."""
    with app.app_context():
        return to_datetime(*args)


class CapsuleTestCase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._tmpdir = tempfile.TemporaryDirectory()
        cls.db_path = os.path.join(cls._tmpdir.name, "metadata.db")
        cls.state_path = os.path.join(cls._tmpdir.name, "state.json")
        cls.digest_path = os.path.join(cls._tmpdir.name, "digests.json")
        cls.freeform_path = os.path.join(cls._tmpdir.name, "freeform.db")
        cls.failures_path = os.path.join(cls._tmpdir.name, "login_failures.json")
        create_database(cls.db_path)
        cls._saved = {key: app.config[key] for key in ("DB_PATH", "STATE_FILE", "DIGEST_FILE", "PUSH_FILE", "FREEFORM_DB", "CONTEXT_DB", "AUTH_PASSWORD", "LOGIN_FAILURES_FILE", "TRUST_FLY_CLIENT_IP", "SETTINGS_FILE")}
        app.config.update(
            DB_PATH=cls.db_path,
            STATE_FILE=cls.state_path,
            DIGEST_FILE=cls.digest_path,
            FREEFORM_DB=cls.freeform_path,
            CONTEXT_DB=os.path.join(cls._tmpdir.name, "context.db"),
            PUSH_FILE=os.path.join(cls._tmpdir.name, "push.json"),
            AUTH_PASSWORD=TEST_PASSWORD,
            LOGIN_FAILURES_FILE=cls.failures_path,
            SETTINGS_FILE=os.path.join(cls._tmpdir.name, "settings.json"),
            TRUST_FLY_CLIENT_IP=True,
            TESTING=True,
        )

    @classmethod
    def tearDownClass(cls):
        app.config.update(cls._saved)
        cls._tmpdir.cleanup()

    def setUp(self):
        # Every test starts with no favorites or read marks.
        for path in (self.state_path, self.digest_path, self.freeform_path, self.failures_path,
                     app.config["SETTINGS_FILE"]):
            if os.path.exists(path):
                os.remove(path)
        self.client = app.test_client()
        self.client.environ_base["HTTP_AUTHORIZATION"] = basic_auth_header(
            app.config["AUTH_USERNAME"], TEST_PASSWORD
        )

    def get_unmarked(self, url, **kwargs):
        """A response whose text reads as on screen: search marks split phrases in the HTML."""
        response = self.client.get(url, **kwargs)
        response.data = re.sub(rb"</?mark[^>]*>", b"", response.data)
        return response

    def csrf_headers(self):
        # Puts a known token in the test client's session and returns the header that sends it.
        with self.client.session_transaction() as sess:
            sess["csrf_token"] = "test-csrf-token"
        return {"X-CSRFToken": "test-csrf-token"}

    def favorites_only(self, on=True):
        """Press the star in the navigation bar."""
        return self.client.post(
            "/favorites_only", data={"on": "1" if on else "0"}, headers=self.csrf_headers()
        )


class TestRoutes(CapsuleTestCase):
    def test_index_route(self):
        response = self.client.get("/")
        self.assertEqual(response.status_code, 200)
        self.assertIn(b"random", response.data)

    def test_books_list_route(self):
        response = self.client.get("/books")
        self.assertEqual(response.status_code, 200)
        self.assertIn(b"Flashback", response.data)
        self.assertIn(b"Recently Annotated Books", response.data)
        self.assertIn(b'id="books-search"', response.data)
        self.assertIn(b'id="books-list"', response.data)
        self.assertNotIn(b"All books with highlights", response.data)

    def test_page_titles_use_capsule_prefix(self):
        self.assertIn(b"<title>Capsule | Books</title>", self.client.get("/books").data)
        self.assertIn(b"<title>Capsule | Stats</title>", self.client.get("/stats").data)
        self.assertIn(b"<title>Capsule | Due</title>", self.client.get("/due").data)
        self.assertIn(b"<title>Capsule | Book Two</title>", self.client.get(f"/book/{BOOK_TWO}").data)

    def test_due_page_route(self):
        response = self.client.get("/due")
        self.assertEqual(response.status_code, 200)
        self.assertIn(b"Due for review", response.data)

    def test_due_count_matches_stats_and_drops_after_marking_read(self):
        # Unread highlights are due, so the due list starts with the whole library.
        with app.app_context():
            total, annotations = get_due_annotations()
            self.assertGreater(total, 0)
            self.assertEqual(total, get_review_stats()["due"])
            self.assertEqual(annotations[0]["last_read"], None)

        self.client.post(f"/update_last_read/{annotations[0]['id']}", headers=self.csrf_headers())
        with app.app_context():
            total_after, _ = get_due_annotations()
        self.assertEqual(total_after, total - 1)

    def test_web_app_manifest_is_served_and_linked(self):
        response = self.client.get("/")
        self.assertIn(b'rel="manifest"', response.data)
        self.assertIn(b"manifest.webmanifest", response.data)
        response = self.client.get("/static/manifest.webmanifest")
        self.assertEqual(response.status_code, 200)
        manifest = json.loads(response.data)
        response.close()
        self.assertEqual(manifest["display"], "standalone")
        self.assertEqual({icon["sizes"] for icon in manifest["icons"]}, {"192x192", "512x512"})
        for icon in manifest["icons"]:
            icon_response = self.client.get(icon["src"])
            self.assertEqual(icon_response.status_code, 200)
            icon_response.close()

    def test_book_annotations_route(self):
        response = self.client.get(f"/book/{BOOK_TWO}")
        self.assertEqual(response.status_code, 200)
        self.assertIn(b"focus", response.data)
        self.assertIn(b"Favorited highlight", response.data)

    def test_book_annotations_unknown_book_is_404(self):
        response = self.client.get("/book/999")
        self.assertEqual(response.status_code, 404)

    def test_toggle_favorite_route(self):
        response = self.client.post(f"/toggle_favorite/{NOTE_ID}", headers=self.csrf_headers())
        self.assertEqual(response.status_code, 200)
        self.assertTrue(json.loads(response.data)["success"])
        with app.app_context():
            self.assertTrue(is_favorite(NOTE_ID))

    def test_favorite_button_has_a_name_and_says_whether_it_is_on(self):
        def button():
            page = self.client.get(f"/focused?annotation_id={NOTE_ID}&stay=1").get_data(as_text=True)
            return re.search(r'<button[^>]*class="favorite-btn"[^>]*>', page).group(0)

        self.assertIn('aria-label="Favorite"', button())
        self.assertIn('aria-pressed="false"', button())
        self.client.post(f"/toggle_favorite/{NOTE_ID}", headers=self.csrf_headers())
        self.assertIn('aria-pressed="true"', button())

    def test_highlight_arrows_have_names(self):
        page = self.client.get("/").get_data(as_text=True)
        for element_id, name in (("prevHighlight", "Previous highlight"),
                                 ("nextHighlight", "Next highlight")):
            self.assertRegex(page, rf'<button id="{element_id}"[^>]*aria-label="{name}"')

    def test_toggle_favorite_without_csrf_token_is_forbidden(self):
        response = self.client.post(f"/toggle_favorite/{NOTE_ID}")
        self.assertEqual(response.status_code, 403)
        with app.app_context():
            self.assertFalse(is_favorite(NOTE_ID))

    def test_toggle_favorite_with_wrong_csrf_token_is_forbidden(self):
        self.csrf_headers()
        response = self.client.post(
            f"/toggle_favorite/{NOTE_ID}", headers={"X-CSRFToken": "wrong"}
        )
        self.assertEqual(response.status_code, 403)
        with app.app_context():
            self.assertFalse(is_favorite(NOTE_ID))

    def test_non_ascii_csrf_header_is_forbidden_not_a_server_error(self):
        # compare_digest raises on non-ASCII str; the check compares bytes instead.
        self.csrf_headers()
        response = self.client.post(
            f"/toggle_favorite/{NOTE_ID}", headers={"X-CSRFToken": "caf\u00e9"}
        )
        self.assertEqual(response.status_code, 403)

    def test_toggle_favorite_route_returns_stored_state(self):
        first = json.loads(self.client.post(
            f"/toggle_favorite/{NOTE_ID}", headers=self.csrf_headers()).data)
        second = json.loads(self.client.post(
            f"/toggle_favorite/{NOTE_ID}", headers=self.csrf_headers()).data)
        self.assertTrue(first["is_favorite"])
        self.assertFalse(second["is_favorite"])

    def test_update_last_read_route_returns_server_formatted_time(self):
        response = self.client.post(
            f"/update_last_read/{NOTE_ID}", headers=self.csrf_headers())
        data = json.loads(response.data)
        self.assertEqual(data["display"], "just now")
        self.assertEqual(data["title"], shown_date(data["new_timestamp"], "%Y-%m-%d %H:%M"))

    def test_requires_login(self):
        self.client.environ_base.pop("HTTP_AUTHORIZATION")
        response = self.client.get("/")
        self.assertEqual(response.status_code, 401)
        self.assertIn("Basic", response.headers["WWW-Authenticate"])

    def test_wrong_password_is_rejected(self):
        self.client.environ_base["HTTP_AUTHORIZATION"] = basic_auth_header(
            app.config["AUTH_USERNAME"], "wrong"
        )
        self.assertEqual(self.client.get("/").status_code, 401)

    def test_wrong_username_is_rejected(self):
        self.client.environ_base["HTTP_AUTHORIZATION"] = basic_auth_header(
            "someone-else", TEST_PASSWORD
        )
        self.assertEqual(self.client.get("/").status_code, 401)

    def test_login_is_required_for_posts_too(self):
        self.client.environ_base.pop("HTTP_AUTHORIZATION")
        response = self.client.post(f"/toggle_favorite/{NOTE_ID}", headers=self.csrf_headers())
        self.assertEqual(response.status_code, 401)
        with app.app_context():
            self.assertFalse(is_favorite(NOTE_ID))

    def test_unset_password_refuses_everything(self):
        saved = app.config["AUTH_PASSWORD"]
        app.config["AUTH_PASSWORD"] = None
        try:
            with self.assertLogs(app.logger, "ERROR"):
                self.assertEqual(self.client.get("/").status_code, 503)
        finally:
            app.config["AUTH_PASSWORD"] = saved

    def test_pages_embed_csrf_token(self):
        response = self.client.get("/")
        self.assertIn(b'name="csrf-token"', response.data)

    def test_favorites_only_rejects_get(self):
        response = self.client.get("/favorites_only?on=1")
        self.assertEqual(response.status_code, 405)

    def test_favorites_route(self):
        with app.app_context():
            toggle_favorite(FAVORITE_ID)
        response = self.client.get("/favorites")
        self.assertEqual(response.status_code, 200)
        self.assertIn(b"Favorited highlight", response.data)

    def test_focused_view_route(self):
        response = self.client.get(f"/focused?book_id={BOOK_TWO}&index=0")
        self.assertEqual(response.status_code, 200)
        self.assertIn(b'id="next-link"', response.data)

        response = self.client.get("/focused?index=0")
        self.assertEqual(response.status_code, 200)
        self.assertIn(b'id="next-link"', response.data)
        # The up/down HUD buttons would cover the bottom link bar, so they are not rendered here.
        self.assertNotIn(b'id="prevHighlight"', response.data)
        self.assertNotIn(b'id="nextHighlight"', response.data)

    def test_focused_link_is_not_in_menu(self):
        response = self.client.get("/books")
        self.assertNotIn(b'href="/focused"', response.data)
        # The books page has no highlights to step through, so the up/down HUD is not rendered.
        self.assertNotIn(b'id="nextHighlight"', response.data)
        self.assertNotIn(b'id="prevHighlight"', response.data)

    def test_focused_view_with_no_highlights_shows_message(self):
        empty_path = os.path.join(self.__class__._tmpdir.name, "empty.db")
        create_database(empty_path, with_rows=False)
        with database_at(empty_path):
            response = self.client.get("/focused")
        self.assertEqual(response.status_code, 200)
        self.assertIn(b"No highlights to show", response.data)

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
        self.assertIn(b'No book titled "Nowhere"', response.data)
        self.assertNotIn(b"Favorited highlight", response.data)

    def test_search_page_lists_books_for_autocomplete(self):
        response = self.get_unmarked("/search")
        self.assertIn(b'<option value="Book Two">', response.data)
        self.assertIn(b'<option value="Book Three">', response.data)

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

    def search(self, **params):
        return self.get_unmarked("/search", query_string=params).get_data(as_text=True)

    def add_accented_highlight(self):
        with app.app_context():
            add_highlight("book", "Tóték és Łódź", "Az Őrnagy és a margóvágó", notes="Gyönyörű jegyzet")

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


    def marked_words(self, url, **kwargs):
        page = self.client.get(url, **kwargs).get_data(as_text=True)
        return re.findall(r"<mark[^>]*>(.*?)</mark>", page)

    def add_freeform(self, text, notes=None):
        with app.app_context():
            return add_highlight("other", "Scraps", text, notes=notes)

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

    @mock.patch("app.SEARCH_PAGE_SIZE", 2)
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

    @mock.patch("app.SEARCH_PAGE_SIZE", 2)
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

    @mock.patch("app.SEARCH_PAGE_SIZE", 2)
    def test_search_page_out_of_range_shows_the_nearest_page(self):
        for given, shown in (("99", 2), ("0", 1), ("-3", 1), ("abc", 1)):
            with self.subTest(page=given):
                response = self.client.get(f"/search?q=highlight&page={given}")
                self.assertIn(f"Page {shown} of 2".encode(), response.data)

    @mock.patch("app.SEARCH_PAGE_SIZE", 2)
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

    @mock.patch("app.SEARCH_PAGE_SIZE", 2)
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


def menu_data(html):
    """The data each card's "⋯" menu is filled from, one dict per card, in page order."""
    return [
        {name: unescape(value) for name, value in re.findall(r'data-([a-z-]+)="([^"]*)"', tag)}
        for tag in re.findall(r"<details data-menu data-card-menu[^>]*>", html)
    ]


class TestShareButton(CapsuleTestCase):
    """What script.js draws a highlight's share image from: the card's text and its menu."""

    def page(self, url):
        return self.client.get(url).get_data(as_text=True)

    def shared(self, url):
        keys = {"share-text": "text", "title": "title", "author": "author"}
        return [{keys[k]: v for k, v in menu.items() if k in keys} for menu in menu_data(self.page(url))]

    def passages(self, url):
        found = re.findall(r"<p[^>]*data-highlight-text[^>]*>(.*?)</p>", self.page(url), re.S)
        return [unescape(text).strip() for text in found]

    def test_menu_names_the_book_and_authors_and_the_card_holds_the_text(self):
        url = f"/book/{BOOK_TWO}"
        book = {"title": "Book Two", "author": "Örkény Example & Sample, Jr."}
        self.assertEqual(self.shared(url), [book, book])
        self.assertEqual(self.passages(url), ["Highlight with a note", "Favorited highlight"])

    def test_book_without_an_author(self):
        self.assertEqual(self.shared(f"/book/{BOOK_THREE}"), [{"title": "Book Three", "author": ""}])

    def test_context_view_menu_carries_the_passage_itself(self):
        self.assertEqual(
            self.shared(f"/focused?annotation_id={NOTE_ID}&context=1"),
            [{"text": "Highlight with a note", "title": "Book Two", "author": "Örkény Example & Sample, Jr."}],
        )

    def test_freeform_highlight_uses_its_collection_title(self):
        with app.app_context():
            add_highlight("other", 'A "quoted" <title>', 'Line one\nline "two" <b>')
        self.assertEqual(self.shared("/freeform"), [{"title": 'A "quoted" <title>', "author": ""}])
        self.assertEqual(self.passages("/freeform"), ['Line one\nline "two" <b>'])

    def test_every_page_with_cards_has_the_dialog(self):
        for url in ("/", f"/book/{BOOK_TWO}", "/focused", "/digest/today"):
            with self.subTest(url=url):
                self.assertIn('id="share-dialog"', self.page(url))


class TestCardMenu(CapsuleTestCase):
    """Favorite and "mark as read" stay on the card; the other actions are behind "⋯".
    The menu is on the page once, and script.js copies it into a card that is opened."""

    def page(self, url):
        return self.client.get(url).get_data(as_text=True)

    def template(self, url):
        html = self.page(url)
        start = html.index('<template id="card-menu-template">')
        return html[start:html.index("</template>", start)]

    def test_actions_are_on_the_page_once_however_many_cards(self):
        url = f"/book/{BOOK_TWO}"
        self.assertEqual(len(menu_data(self.page(url))), 2)
        for action in ("note-btn", "edit-tags-btn", "copy-btn", "share-btn", "archive-btn", "delete-btn",
                       "data-calibre-link", "data-edit-link"):
            with self.subTest(action=action):
                self.assertEqual(len(re.findall(rf'<[^>]*[" ]{action}[" >]', self.page(url))), 1)
                self.assertIn(action, self.template(url))
        for present in ("favorite-btn", "last-read-btn"):
            self.assertNotIn(present, self.template(url))

    def test_each_card_says_what_its_menu_acts_on(self):
        menu = menu_data(self.page(f"/book/{BOOK_TWO}"))[0]
        self.assertEqual(menu["annotation-id"], NOTE_ID)
        self.assertEqual(menu["archived"], "false")
        self.assertIn("calibre://", menu["calibre-url"])
        self.assertNotIn("edit-url", menu)

    def test_freeform_highlight_can_be_edited_and_not_opened_in_calibre(self):
        with app.app_context():
            annot_id = add_highlight("other", "Sayings", "Freeform passage")
        menu = menu_data(self.page("/freeform"))[0]
        self.assertEqual(menu["edit-url"], f"/freeform/{annot_id}/edit")
        self.assertNotIn("calibre-url", menu)

    def test_archived_highlight_says_so(self):
        self.client.post(f"/toggle_archived/{NOTE_ID}", headers=self.csrf_headers())
        self.assertEqual(menu_data(self.page("/archived"))[0]["archived"], "true")

    def test_each_icon_is_drawn_once_and_referred_to(self):
        html = self.page(f"/book/{BOOK_TWO}")
        card = html[html.index("transition-all duration-300 highlight"):]
        card = card[:card.index("</details>")]
        self.assertNotIn("<path", card)
        symbols = re.findall(r'<symbol id="([^"]+)"', html)
        self.assertEqual(len(symbols), len(set(symbols)))
        self.assertLessEqual(set(re.findall(r'<use href="#([^"]+)"', html)), set(symbols))

    def test_share_preview_offers_a_light_and_a_dark_theme(self):
        html = self.client.get("/").get_data(as_text=True)
        self.assertEqual(re.findall(r'name="share-theme" value="(\w+)"', html), ["light", "dark"])


class TestCalibreLink(CapsuleTestCase):
    def change_highlight(self, format, start_cfi=None):
        """Give the highlight with a note another format or position, for one test."""
        with contextlib.closing(sqlite3.connect(self.db_path)) as conn, conn:
            before = conn.execute(
                "SELECT format, annot_data FROM annotations WHERE annot_id = ?", (NOTE_ID,)).fetchone()
            data = json.loads(before[1])
            if start_cfi:
                data["start_cfi"] = start_cfi
            conn.execute("UPDATE annotations SET format = ?, annot_data = ? WHERE annot_id = ?",
                         (format, json.dumps(data), NOTE_ID))

        def restore():
            with contextlib.closing(sqlite3.connect(self.db_path)) as conn, conn:
                conn.execute("UPDATE annotations SET format = ?, annot_data = ? WHERE annot_id = ?",
                             (*before, NOTE_ID))

        self.addCleanup(restore)

    def links(self, url):
        page = self.client.get(url, follow_redirects=True).get_data(as_text=True)
        return [link for link in re.findall(r'data-calibre-url="(calibre://[^"]*)"', page)
                if "[mine]" in link]

    def test_link_asks_for_the_format_the_highlight_was_made_in(self):
        self.change_highlight("AZW3", start_cfi="/2/4[mine]/1:0")
        toggle_urls = [f"/toggle_favorite/{NOTE_ID}", f"/update_last_read/{NOTE_ID}"]
        self.client.post(toggle_urls[0], headers=self.csrf_headers())
        with self.client.session_transaction() as sess:
            sess.pop("favorites_only", None)
        pages = [f"/book/{BOOK_TWO}", f"/focused?annotation_id={NOTE_ID}",
                 f"/focused?annotation_id={NOTE_ID}&context=1", "/highlights_with_notes",
                 "/search?q=note", "/favorites", "/due", f"/review?ids={NOTE_ID}"]

        def check(url):
            links = self.links(url)
            self.assertTrue(links, url)
            for link in links:
                self.assertIn(f"/{BOOK_TWO}/AZW3?open_at=", link, url)

        for url in pages:
            check(url)
        self.client.post(f"/tags/add/{NOTE_ID}", data={"tags": "kept"}, headers=self.csrf_headers())
        check("/tag?name=kept")
        self.client.post(f"/toggle_archived/{NOTE_ID}", headers=self.csrf_headers())
        check("/archived")

    def test_position_from_the_book_file_cannot_break_out_of_the_link(self):
        self.change_highlight("EPUB", start_cfi='/2/4[a"onclick="x]/1:0')
        page = self.client.get(f"/book/{BOOK_TWO}").get_data(as_text=True)
        self.assertNotIn('"onclick="', page)
        self.assertIn("&#34;onclick=&#34;", page)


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


class TestQueries(CapsuleTestCase):
    def test_get_random_annotations(self):
        with app.app_context():
            annotations = get_random_annotations()
        self.assertEqual(len(annotations), 3)
        for annotation in annotations:
            for key in ("id", "text", "book_title", "book_id", "timestamp"):
                self.assertIn(key, annotation)
            self.assertNotEqual(annotation["id"], EMPTY_TEXT_ID)

    def test_random_filter_returns_all_matches_when_fewer_than_three(self):
        # Regression: filters used to be applied after sampling, so a narrow
        # filter could return fewer results than exist.
        with app.app_context():
            toggle_favorite(FAVORITE_ID)
            annotations = get_random_annotations(favorite_filter=True)
        self.assertEqual([a["id"] for a in annotations], [FAVORITE_ID])

    def test_random_filter_finds_rare_match_in_large_library(self):
        # The old query took 1000 random rows before filtering, so a single
        # favorite among 1300 highlights was often missed.
        large_path = os.path.join(self.__class__._tmpdir.name, "large.db")
        create_database(large_path, with_rows=False)
        conn = sqlite3.connect(large_path)
        conn.executemany(
            "INSERT INTO annotations (id, annot_id, book, timestamp, annot_data) VALUES (?, ?, ?, ?, ?)",
            [(i, _uid(i), BOOK_ONE, 1.0, _annot_data(f"Filler {i}")) for i in range(100, 1400)],
        )
        conn.commit()
        conn.close()

        with database_at(large_path), app.app_context():
            toggle_favorite(_uid(1250))
            annotations = get_random_annotations(favorite_filter=True)
        self.assertEqual([a["id"] for a in annotations], [_uid(1250)])

    def test_random_read_filter(self):
        with app.app_context():
            update_last_read(NOTE_ID)
            unread = get_random_annotations(read_filter=False)
            read = get_random_annotations(read_filter=True)
        self.assertEqual([a["id"] for a in read], [NOTE_ID])
        self.assertNotIn(NOTE_ID, [a["id"] for a in unread])
        self.assertEqual(len(unread), 3)

    def test_random_filter_with_no_matches_returns_empty(self):
        with app.app_context():
            self.assertEqual(get_random_annotations(favorite_filter=True), [])

    def test_get_books_with_annotations(self):
        with app.app_context():
            books = get_books_with_annotations()
        self.assertEqual(len(books), 3)
        for book in books:
            for key in ("book_id", "book_title", "annotation_count"):
                self.assertIn(key, book)

    def test_get_books_with_annotations_lists_authors(self):
        with app.app_context():
            authors = {b["book_title"]: b["authors"] for b in get_books_with_annotations()}
        self.assertEqual(authors, {
            "Book One": "Ada Writer",
            "Book Two": "Örkény Example & Sample, Jr.",
            "Book Three": "",
        })

    def test_get_book_annotations(self):
        with app.app_context():
            book_data = get_book_annotations(BOOK_TWO)
        self.assertIsNotNone(book_data)
        self.assertEqual(book_data["book_title"], "Book Two")
        self.assertEqual(len(book_data["annotations"]), 2)

    def test_get_book_annotations_with_filter(self):
        with app.app_context():
            toggle_favorite(FAVORITE_ID)
            book_data = get_book_annotations(BOOK_TWO, favorite_filter=True)
        self.assertEqual([a["id"] for a in book_data["annotations"]], [FAVORITE_ID])

    def test_get_favorited_annotations(self):
        with app.app_context():
            toggle_favorite(FAVORITE_ID)
            favorited = get_favorited_annotations()
        self.assertEqual(list(favorited.keys()), [BOOK_TWO])
        self.assertEqual([a["id"] for a in favorited[BOOK_TWO]["annotations"]], [FAVORITE_ID])

    def test_get_focus_sequence(self):
        with app.app_context():
            sequence = get_focus_sequence()
        self.assertEqual(len(sequence), 6)  # the empty-text highlight is excluded
        self.assertEqual(sequence, sorted(sequence, key=lambda a: a["timestamp"], reverse=True))

    def test_get_recent_books(self):
        with app.app_context():
            recent_books = get_recent_books()
        self.assertEqual(len(recent_books), 3)
        for book in recent_books:
            for key in ("book_id", "book_title", "latest_annotation"):
                self.assertIn(key, book)

    def test_get_flashback_annotations(self):
        with app.app_context():
            flashback = get_flashback_annotations()
        self.assertIn(flashback["years_ago"], (1, 2, 3))
        self.assertEqual(len(flashback["books"]), 1)
        self.assertIn(flashback["books"][0]["annotation_id"], FLASHBACK_IDS)

    def test_flashback_filter_with_no_matches_returns_no_books(self):
        with app.app_context():
            flashback = get_flashback_annotations(read_filter=True)
        self.assertEqual(flashback["books"], [])

    def test_favorites_functionality(self):
        with app.app_context():
            initial_state = is_favorite(NOTE_ID)
            toggle_favorite(NOTE_ID)
            self.assertNotEqual(initial_state, is_favorite(NOTE_ID))
            toggle_favorite(NOTE_ID)
            self.assertEqual(initial_state, is_favorite(NOTE_ID))


class TestAnnotationShape(CapsuleTestCase):
    KEYS = {"id", "book_id", "book_title", "text", "notes", "capsule_note", "format",
            "spine_index", "start_cfi", "timestamp", "chapter_name", "is_favorite",
            "last_read", "is_archived", "tags"}

    def test_every_list_returns_highlights_with_the_same_fields(self):
        with app.app_context():
            add_highlight("book", "Paper Book", "Kept in a collection", notes="Its note")
            toggle_favorite(NOTE_ID)
            toggle_archived(THIRD_BOOK_ID)
            add_tags(NOTE_ID, ["theme"])

            def first(groups):
                return next(iter(groups.values()))["annotations"][0]

            found = {
                "book": get_book_annotations(BOOK_TWO)["annotations"][0],
                "favorites": first(get_favorited_annotations()),
                "archived": first(models.get_archived_annotations()),
                "freeform": first(get_freeform_annotations()),
                "notes": first(models.get_highlights_with_notes()),
                "tag": first(models.get_tagged_annotations("theme")[1]),
                "search": models.search_annotations("note")[0],
                "due": get_due_annotations()[1][0],
                "single": models.get_highlight_source(NOTE_ID),
            }

        for view, annotation in found.items():
            with self.subTest(view=view):
                extra = {"calibre_note"} if view == "single" else set()
                self.assertEqual(set(annotation), self.KEYS | extra)


class TestSessionCookie(CapsuleTestCase):
    def test_cookie_is_not_sent_with_requests_from_other_sites(self):
        response = self.client.get("/login")
        self.assertIn("SameSite=Lax", response.headers["Set-Cookie"])

    def test_cookie_needs_https_on_fly_only(self):
        # The dev server is plain http, where a Secure cookie would never come back.
        def config(env):
            spec = importlib.util.spec_from_file_location("fresh_config", "config.py")
            module = importlib.util.module_from_spec(spec)
            with mock.patch.dict(os.environ, env, clear=True):
                spec.loader.exec_module(module)
            return module.Config

        self.assertTrue(config({"FLY_APP_NAME": "capsul"}).SESSION_COOKIE_SECURE)
        self.assertFalse(config({}).SESSION_COOKIE_SECURE)


class TestHealthCheck(CapsuleTestCase):
    def setUp(self):
        super().setUp()
        self.client.environ_base.pop("HTTP_AUTHORIZATION")

    def test_healthy_without_logging_in(self):
        response = self.client.get("/healthz")
        self.assertEqual((response.status_code, response.data), (200, b"ok"))

    def test_unhealthy_when_the_library_cannot_be_read(self):
        with database_at(os.path.join(self._tmpdir.name, "missing.db")):
            with self.assertLogs(app.logger, "ERROR"):
                response = self.client.get("/healthz")
        self.assertEqual(response.status_code, 503)


class TestErrorPages(CapsuleTestCase):
    BROWSER = {"Accept": "text/html,application/xhtml+xml,*/*;q=0.8"}

    def test_missing_page_links_home(self):
        for url in ("/no-such-page", "/book/999"):
            with self.subTest(url=url):
                response = self.client.get(url, headers=self.BROWSER)
                self.assertEqual(response.status_code, 404)
                self.assertIn(b"Page not found", response.data)
                self.assertIn(b'href="/"', response.data)

    def test_crash_shows_a_page_with_a_link_home(self):
        with mock.patch.dict(app.config, PROPAGATE_EXCEPTIONS=False):
            with mock.patch("app.get_tag_counts", side_effect=RuntimeError("secret detail")):
                with self.assertLogs(app.logger, "ERROR"):
                    response = self.client.get("/tags", headers=self.BROWSER)
        self.assertEqual(response.status_code, 500)
        self.assertIn(b"Something went wrong", response.data)
        self.assertIn(b'href="/"', response.data)
        self.assertNotIn(b"secret detail", response.data)

    def test_other_errors_get_the_page_too(self):
        response = self.client.post("/search", headers=self.BROWSER)
        self.assertEqual(response.status_code, 403)
        self.assertIn(b'href="/"', response.data)

    def test_scripts_keep_the_plain_error(self):
        response = self.client.get("/no-such-page")
        self.assertEqual(response.status_code, 404)
        self.assertNotIn(b'href="/"', response.data)


class TestStateFile(CapsuleTestCase):
    def test_concurrent_toggles_keep_every_change(self):
        # Without the lock, overlapping read-modify-write cycles drop some of these.
        ids = list(range(1000, 1000 + 16 * 5))
        errors = []

        def worker(chunk):
            try:
                with app.app_context():
                    for annotation_id in chunk:
                        toggle_favorite(annotation_id)
            except Exception as exc:  # surfaced below
                errors.append(exc)

        threads = [threading.Thread(target=worker, args=(ids[i::16],)) for i in range(16)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()

        self.assertEqual(errors, [])
        with open(self.state_path) as f:
            state = json.load(f)
        self.assertEqual(sorted(int(k) for k in state), sorted(ids))
        self.assertTrue(all(entry["favorite"] for entry in state.values()))

    def test_write_leaves_no_temp_files_behind(self):
        with app.app_context():
            toggle_favorite(NOTE_ID)
        leftovers = [
            name for name in os.listdir(os.path.dirname(self.state_path))
            if name.endswith(".tmp")
        ]
        self.assertEqual(leftovers, [])


class TestUndoRead(CapsuleTestCase):
    def write_state(self, state):
        with open(self.state_path, "w") as f:
            json.dump(state, f)

    def entry(self):
        with app.app_context():
            return load_state()[FAVORITE_ID]

    def mark(self):
        response = self.client.post(f"/update_last_read/{FAVORITE_ID}", headers=self.csrf_headers())
        return response.get_json()["new_timestamp"]

    def undo(self, marked_at, annotation_id=FAVORITE_ID):
        return self.client.post(
            f"/undo_last_read/{annotation_id}", data={"marked_at": marked_at},
            headers=self.csrf_headers(),
        )

    def test_undoing_the_first_mark_leaves_the_highlight_unread(self):
        response = self.undo(self.mark())

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.get_json(), {"success": True, "last_read": None, "display": None, "title": None})
        self.assertEqual(self.entry(), {"favorite": False, "last_read": None, "history": []})

    def test_undo_restores_the_earlier_time_count_and_interval(self):
        before = {"favorite": True, "archived": False, "last_read": time.time() - 8 * 86400,
                  "read_count": 3, "interval_days": 7}
        self.write_state({FAVORITE_ID: dict(before)})
        marked_at = self.mark()
        self.assertEqual(self.entry()["interval_days"], 14)

        response = self.undo(marked_at)

        self.assertEqual(response.get_json()["last_read"], before["last_read"])
        self.assertEqual(response.get_json()["display"], "1 week ago")
        self.assertEqual(response.get_json()["title"], shown_date(before["last_read"], "%Y-%m-%d %H:%M"))
        # The old read time stays in the history: that reading did happen.
        self.assertEqual(self.entry(), {**before, "history": [before["last_read"]]})

    def test_a_mark_can_only_be_undone_once(self):
        marked_at = self.mark()
        self.undo(marked_at)
        self.assertEqual(self.undo(marked_at).status_code, 409)

    def test_undo_of_a_mark_that_is_no_longer_the_latest_changes_nothing(self):
        first = self.mark()
        self.mark()
        entry = self.entry()

        self.assertEqual(self.undo(first).status_code, 409)
        self.assertEqual(self.entry(), entry)

    def test_undo_rejects_bad_requests(self):
        marked_at = self.mark()
        self.assertEqual(self.undo("soon").status_code, 400)
        self.assertEqual(self.undo(marked_at, annotation_id="5").status_code, 404)
        self.assertEqual(self.undo(marked_at, annotation_id="hl-unknown").status_code, 409)
        self.assertEqual(
            self.client.post(f"/undo_last_read/{FAVORITE_ID}", data={"marked_at": marked_at}).status_code, 403
        )
        with app.app_context():
            self.assertNotIn("hl-unknown", load_state())

    def test_every_mark_is_logged(self):
        first, second = self.mark(), self.mark()
        self.assertEqual(self.entry()["history"], [first, second])

    def test_the_log_starts_with_the_read_time_known_before_it_existed(self):
        self.write_state({FAVORITE_ID: {"favorite": False, "last_read": 1000.0}})
        marked_at = self.mark()
        self.assertEqual(self.entry()["history"], [1000.0, marked_at])


class TestPerformanceAndResources(CapsuleTestCase):
    def test_list_query_reads_state_file_once(self):
        with app.app_context():
            toggle_favorite(FAVORITE_ID)
            with mock.patch("app.models.load_state", wraps=load_state) as spy:
                get_focus_sequence()
                get_favorited_annotations()
        self.assertEqual(spy.call_count, 2)  # once per query, not once per row

    def test_queries_close_their_connections(self):
        opened = []

        def tracking_connection():
            conn = get_db_connection()
            opened.append(conn)
            return conn

        with mock.patch("app.models.get_db_connection", side_effect=tracking_connection), \
                app.app_context():
            get_books_with_annotations()
        self.assertTrue(opened)
        with self.assertRaises(sqlite3.ProgrammingError):
            opened[0].execute("SELECT 1")


class TestStateFileReads(CapsuleTestCase):
    def setUp(self):
        super().setUp()
        with app.app_context():
            toggle_favorite(FAVORITE_ID)
            get_or_create_digest(digest_today())

    def reads(self, url):
        """How often a request reads each of the JSON files."""
        with mock.patch("app.utils._read_json", wraps=utils._read_json) as spy:
            response = self.client.get(url)
            response.get_data()
        self.assertEqual(response.status_code, 200, url)
        return Counter(call.args[0] for call in spy.call_args_list)

    def test_a_page_reads_each_file_at_most_once(self):
        for url in ("/", "/digest/today"):  # The first visit writes the push key.
            self.client.get(url)
        for url in ("/", "/books", f"/book/{BOOK_TWO}", "/focused", "/favorites",
                    "/stats", "/digest/today"):
            reads = self.reads(url)
            self.assertEqual({path: n for path, n in reads.items() if n > 1}, {}, url)

    def test_unchanged_files_are_not_read_to_look_for_old_ids(self):
        self.client.get("/")

        with mock.patch("app.utils._read_json", wraps=utils._read_json) as spy:
            self.client.get("/static/js/script.js").close()

        self.assertEqual(spy.call_count, 0)

    def test_old_ids_put_back_while_running_are_still_moved(self):
        self.client.get("/")
        with open(self.state_path, "w") as f:
            json.dump({"5": {"favorite": True, "last_read": None}}, f)

        self.client.get("/")

        with open(self.state_path) as f:
            self.assertEqual(list(json.load(f)), [FAVORITE_ID])
        os.remove(self.state_path + ".before-annot-id")

    def test_a_write_is_seen_by_the_rest_of_the_request(self):
        with app.test_request_context():
            self.assertTrue(load_state()[FAVORITE_ID]["favorite"])
            toggle_favorite(FAVORITE_ID)
            self.assertFalse(load_state()[FAVORITE_ID]["favorite"])


class TestFocusedAllBooks(CapsuleTestCase):
    def test_only_the_highlight_on_screen_is_loaded_in_full(self):
        for url in ("/focused?index=2", f"/focused?annotation_id={NOTE_ID}", f"/focused?near={NOTE_ID}"):
            with mock.patch("app.get_related_annotations", return_value=[]), \
                    mock.patch("app.models.chapter_array_to_str", return_value="Chapter") as loaded:
                response = self.client.get(url)
            self.assertEqual(response.status_code, 200, url)
            self.assertEqual(loaded.call_count, 1, url)


class TestDates(unittest.TestCase):
    def test_dates_are_shown_in_the_digest_time_zone(self):
        # 2023-11-14 22:13:20 UTC: already the next day fourteen hours east.
        with mock.patch.dict(app.config, DIGEST_TIMEZONE="Pacific/Kiritimati"), app.app_context():
            self.assertEqual(to_datetime(1_700_000_000), "2023-11-15 12:13:20")
            self.assertEqual(exact_time(1_700_000_000), "2023-11-15 12:13")

    def test_years_before_plain_date(self):
        self.assertEqual(years_before(datetime(2026, 12, 20), 1), datetime(2025, 12, 20))

    def test_years_before_leap_day_to_non_leap_year(self):
        self.assertEqual(years_before(datetime(2028, 2, 29), 1), datetime(2027, 2, 28))

    def test_years_before_leap_day_to_leap_year(self):
        self.assertEqual(years_before(datetime(2028, 2, 29), 4), datetime(2024, 2, 29))


DAY = 86400
NOW = 1_800_000_000.0  # fixed clock for the review tests


class TestReview(CapsuleTestCase):
    def write_state(self, state):
        with open(self.state_path, "w") as f:
            json.dump(state, f)

    def test_default_interval_for_entries_without_one(self):
        self.assertEqual(default_interval_days(1), 7)
        self.assertEqual(default_interval_days(2), 14)
        self.assertEqual(default_interval_days(50), MAX_INTERVAL_DAYS)

    def test_first_read_sets_base_interval(self):
        self.assertEqual(next_interval_days(7, None, NOW), 7)

    def test_early_mark_keeps_interval(self):
        self.assertEqual(next_interval_days(7, NOW - 2 * DAY, NOW), 7)

    def test_on_time_mark_doubles_interval(self):
        self.assertEqual(next_interval_days(7, NOW - 7 * DAY, NOW), 14)

    def test_mark_up_to_one_interval_late_still_doubles(self):
        self.assertEqual(next_interval_days(7, NOW - 14 * DAY, NOW), 14)

    def test_mark_more_than_one_interval_late_resets(self):
        self.assertEqual(next_interval_days(7, NOW - 30 * DAY, NOW), 7)
        self.assertEqual(next_interval_days(100, NOW - 500 * DAY, NOW), 7)

    def test_interval_is_capped(self):
        self.assertEqual(next_interval_days(300, NOW - 300 * DAY, NOW), MAX_INTERVAL_DAYS)

    def test_unread_weight_is_fixed(self):
        self.assertEqual(review_weight(None, 0, NOW), UNREAD_WEIGHT)

    def test_weight_is_one_when_due(self):
        last_read = NOW - 14 * DAY
        self.assertAlmostEqual(review_weight(last_read, 14, NOW), 1.0)

    def test_weight_grows_when_overdue_and_is_capped(self):
        self.assertAlmostEqual(review_weight(NOW - 28 * DAY, 14, NOW), 2.0)
        self.assertEqual(review_weight(NOW - 1000 * DAY, 14, NOW), UNREAD_WEIGHT)

    def test_recent_read_has_minimum_weight(self):
        self.assertEqual(review_weight(NOW, 7, NOW), MIN_WEIGHT)

    def test_more_reads_means_longer_wait(self):
        last_read = NOW - 14 * DAY
        self.assertLess(review_weight(last_read, 14, NOW), review_weight(last_read, 7, NOW))

    def test_old_read_gets_reset_wait_and_is_due_after_marking(self):
        # A highlight last read in 2024, marked once under the old rules, with no stored interval.
        long_ago = datetime(2024, 6, 1).timestamp()
        self.write_state({str(NOTE_ID): {"favorite": False, "last_read": long_ago}})
        self.client.post(f"/update_last_read/{NOTE_ID}", headers=self.csrf_headers())
        with app.app_context():
            entry = load_state()[str(NOTE_ID)]
        self.assertEqual(entry["interval_days"], 7)
        self.assertEqual(entry["read_count"], 2)

    def test_focused_view_reports_overdue_highlight(self):
        long_ago = datetime(2024, 6, 1).timestamp()
        self.write_state({str(NOTE_ID): {"favorite": False, "last_read": long_ago}})
        response = self.client.get(f"/focused?book_id={BOOK_TWO}&index=0")
        self.assertIn(b"Current wait: 7 days.", response.data)
        self.assertIn(b"Overdue by", response.data)

    def test_marking_read_increments_count(self):
        self.write_state({})
        self.client.post(f"/update_last_read/{NOTE_ID}", headers=self.csrf_headers())
        self.client.post(f"/update_last_read/{NOTE_ID}", headers=self.csrf_headers())
        with app.app_context():
            self.assertEqual(read_count(load_state(), NOTE_ID), 2)

    def test_legacy_entry_without_count_counts_as_one_mark(self):
        self.write_state({str(NOTE_ID): {"favorite": False, "last_read": NOW}})
        self.client.post(f"/update_last_read/{NOTE_ID}", headers=self.csrf_headers())
        with app.app_context():
            self.assertEqual(read_count(load_state(), NOTE_ID), 2)

    def test_weighted_pick_prefers_unread(self):
        # Every highlight except THIRD_BOOK_ID was read just now, so it has minimum weight.
        now = datetime.now().timestamp()
        state = {
            str(i): {"favorite": False, "last_read": now, "read_count": 1}
            for i in (*FLASHBACK_IDS, NOTE_ID, FAVORITE_ID)
        }
        self.write_state(state)
        random.seed(1234)
        hits = 0
        with app.app_context():
            for _ in range(300):
                picked = _weighted_pick_ids(None, None, 1, now)
                hits += picked == [THIRD_BOOK_ID]
        self.assertGreater(hits, 240)

    def test_weighted_pick_returns_distinct_ids_and_respects_filters(self):
        self.write_state({str(FAVORITE_ID): {"favorite": True, "last_read": None}})
        with app.app_context():
            picked = _weighted_pick_ids(True, None, 3, time.time())
            self.assertEqual(picked, [FAVORITE_ID])
            picked = _weighted_pick_ids(None, None, 3, time.time())
        self.assertEqual(len(picked), 3)
        self.assertEqual(len(set(picked)), 3)
        self.assertNotIn(EMPTY_TEXT_ID, picked)

    def test_stats_on_empty_state(self):
        self.write_state({})
        with app.app_context():
            stats = get_review_stats(NOW)
        self.assertEqual(stats["total"], 6)
        self.assertEqual(stats["unread"], 6)
        self.assertEqual(stats["read"], 0)
        self.assertEqual(stats["due"], 6)
        self.assertEqual(stats["buckets"][0], ("Never read", 6))

    def test_stats_counts_reads_and_favorites(self):
        self.write_state({
            str(NOTE_ID): {"favorite": True, "last_read": NOW - 2 * DAY, "read_count": 3},
            str(FAVORITE_ID): {"favorite": False, "last_read": NOW - 60 * DAY, "read_count": 1},
        })
        with app.app_context():
            stats = get_review_stats(NOW)
        self.assertEqual(stats["read"], 2)
        self.assertEqual(stats["unread"], 4)
        self.assertEqual(stats["favorites"], 1)
        self.assertEqual(stats["marks"], 4)
        self.assertEqual(stats["read_last_7_days"], 1)
        self.assertEqual(stats["read_last_30_days"], 1)
        self.assertEqual(stats["marks_per_read"], 2.0)

    def test_stats_page_has_no_hud(self):
        self.write_state({})
        response = self.client.get("/stats")
        self.assertNotIn(b'id="prevHighlight"', response.data)
        self.assertNotIn(b'id="filter-menu"', response.data)

    def test_focused_view_shows_repetition_for_current_highlight(self):
        self.write_state({})
        response = self.client.get(f"/focused?book_id={BOOK_TWO}&index=0")
        self.assertIn(b"Never read.", response.data)

        self.client.post(f"/update_last_read/{NOTE_ID}", headers=self.csrf_headers())
        self.client.post(f"/update_last_read/{NOTE_ID}", headers=self.csrf_headers())
        response = self.client.get(f"/focused?book_id={BOOK_TWO}&index=0")
        self.assertIn(b"Marked read 2 times.", response.data)
        self.assertIn(b"Current wait: 7 days.", response.data)

    def test_stats_route_renders(self):
        self.write_state({})
        response = self.client.get("/stats")
        self.assertEqual(response.status_code, 200)
        self.assertIn(b"How random picks work", response.data)
        self.assertIn(b"Never read", response.data)


def paris_today():
    return datetime.now(ZoneInfo("Europe/Paris")).date()


class TestDigest(CapsuleTestCase):
    def write_state(self, entries):
        with open(self.state_path, "w") as f:
            json.dump(entries, f)

    def read_just_now(self, *annotation_ids):
        now = time.time()
        return {
            str(i): {"favorite": False, "last_read": now, "read_count": 1, "interval_days": 7}
            for i in annotation_ids
        }

    def stored_today(self):
        with open(self.digest_path) as f:
            return json.load(f)[paris_today().isoformat()]

    def test_digest_page_has_three_unread_highlights_and_no_empty_one(self):
        response = self.client.get("/digest/today")
        self.assertEqual(response.status_code, 200)
        picked = self.stored_today()
        self.assertEqual(len(picked), 3)
        self.assertEqual(len(set(picked)), 3)
        self.assertNotIn(EMPTY_TEXT_ID, picked)

    def test_digest_is_stable_after_marking_and_opening_does_not_mark(self):
        self.client.get("/digest/today")
        before = self.stored_today()
        marks = self.read_just_now(*before)  # mark all three read
        self.write_state(marks)
        response = self.client.get("/digest/today")
        self.assertEqual(self.stored_today(), before)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(self.client.get("/digest/today.txt").status_code, 200)
        with open(self.state_path) as f:
            self.assertEqual(json.load(f), marks)  # opening the digest added no marks

    def test_due_highlights_are_picked_before_not_due_ones(self):
        # 1-3 were read just now (not due yet). 4-6 are unread, which counts as due.
        self.write_state(self.read_just_now(*FLASHBACK_IDS))
        self.client.get("/digest/today")
        self.assertEqual(set(self.stored_today()), {NOTE_ID, FAVORITE_ID, THIRD_BOOK_ID})

    def test_digest_fills_with_not_due_highlights_when_few_are_due(self):
        self.write_state(self.read_just_now(*map(_uid, (2, 3, 4, 5, 6))))  # only 1 is due
        self.client.get("/digest/today")
        picked = self.stored_today()
        self.assertEqual(len(picked), 3)
        self.assertEqual(len(set(picked)), 3)
        self.assertIn(_uid(1), picked)

    def test_text_version_for_shortcut(self):
        self.client.get("/digest/today")
        response = self.client.get("/digest/today.txt")
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.mimetype.startswith("text/plain"))
        body = response.get_data(as_text=True)
        today = paris_today().isoformat()
        label = paris_today().strftime("%A %d %B %Y")
        self.assertTrue(body.startswith(f"{label}\n"))
        self.assertNotIn("Capsule digest", body)
        self.assertIn("1. ", body)
        self.assertIn(f"/digest/{today}", body)

    def test_stored_past_digest_is_shown_without_creating_one(self):
        with open(self.digest_path, "w") as f:
            json.dump({"2026-01-02": list(FLASHBACK_IDS)}, f)
        response = self.client.get("/digest/2026-01-02")
        self.assertEqual(response.status_code, 200)
        self.assertIn(b"Flashback one year ago", response.data)

    def test_missing_past_future_and_malformed_days_are_404(self):
        tomorrow = (paris_today() + timedelta(days=1)).isoformat()
        for path in ("/digest/2000-01-01", f"/digest/{tomorrow}", "/digest/yesterday",
                     "/digest/2026-13-01", "/digest/2026-1-1", "/digest/2000-01-01.txt"):
            self.assertEqual(self.client.get(path).status_code, 404, path)

    def test_empty_digest_says_so(self):
        with open(self.digest_path, "w") as f:
            json.dump({paris_today().isoformat(): []}, f)
        self.assertIn("No highlights to show yet.", self.client.get("/digest/today.txt").get_data(as_text=True))
        self.assertIn(b"No highlights to show yet.", self.client.get("/digest/today").data)

    def test_digest_requires_login(self):
        anonymous = app.test_client()
        self.assertEqual(anonymous.get("/digest/today").status_code, 401)
        self.assertEqual(anonymous.get("/digest/today.txt").status_code, 401)

    def test_digest_page_has_no_filter_or_navigation_hud(self):
        response = self.client.get("/digest/today")
        self.assertNotIn(b"prevHighlight", response.data)

    def store_digest_days(self, *days):
        with open(self.digest_path, "w") as f:
            json.dump({day: [NOTE_ID] for day in days}, f)

    def day_links(self, path):
        response = self.client.get(path)
        self.assertEqual(response.status_code, 200, path)
        return dict(re.findall(r'<a rel="(prev|next)" href="([^"]+)"', response.get_data(as_text=True)))

    def test_past_day_links_to_the_nearest_stored_days(self):
        self.store_digest_days("2026-01-09", "2026-01-02", "2026-01-05")  # not in date order
        self.assertEqual(
            self.day_links("/digest/2026-01-05"),
            {"prev": "/digest/2026-01-02", "next": "/digest/2026-01-09"},
        )

    def test_oldest_day_has_no_previous_link_and_newest_past_day_leads_to_today(self):
        self.store_digest_days("2026-01-02")  # today's digest is not stored
        self.assertEqual(self.day_links("/digest/2026-01-02"), {"next": "/digest/today"})

    def test_todays_digest_links_back_but_not_forward(self):
        self.store_digest_days("2026-01-02", "2026-01-05", "2999-01-01")
        for path in ("/digest/today", f"/digest/{paris_today().isoformat()}"):
            self.assertEqual(self.day_links(path), {"prev": "/digest/2026-01-05"}, path)

    def test_digest_page_has_a_hidden_offline_note_for_the_service_worker(self):
        page = self.client.get("/digest/today").get_data(as_text=True)
        # sw.js shows the line by removing "hidden" from exactly this text.
        self.assertIn("<p data-offline-note hidden", page)

    def test_digest_page_names_its_day_for_the_offline_copy(self):
        # The service worker reads this to keep the latest digest, not the last one looked at.
        self.store_digest_days("2026-01-02")
        today = paris_today().isoformat()
        for path, day in (("/digest/today", today), (f"/digest/{today}", today), ("/digest/2026-01-02", "2026-01-02")):
            self.assertEqual(self.client.get(path).headers.get("X-Digest-Day"), day, path)

    def test_only_digest_has_no_day_links(self):
        self.assertEqual(self.day_links("/digest/today"), {})


class TestTimeAgo(unittest.TestCase):
    def test_rounds_down_to_the_largest_whole_unit(self):
        now, minute, hour, day = 1_800_000_000.0, 60, 3600, 86400
        cases = [
            (0, "just now"), (59, "just now"),
            (minute, "1 minute ago"), (hour - 1, "59 minutes ago"),
            (hour, "1 hour ago"), (day - 1, "23 hours ago"),
            (day, "1 day ago"), (7 * day - 1, "6 days ago"),
            (7 * day, "1 week ago"), (21 * day, "3 weeks ago"), (30 * day - 1, "4 weeks ago"),
            (30 * day, "1 month ago"), (364 * day, "11 months ago"),
            (365 * day, "1 year ago"), (800 * day, "2 years ago"),
        ]
        for seconds, words in cases:
            self.assertEqual(time_ago(now - seconds, now=now), words, seconds)

    def test_a_time_slightly_in_the_future_is_just_now(self):
        self.assertEqual(time_ago(1_800_000_030.0, now=1_800_000_000.0), "just now")


class TestReadTimeOnPages(CapsuleTestCase):
    def setUp(self):
        super().setUp()
        self.read_at = time.time() - 22 * 86400
        with open(self.state_path, "w") as f:
            json.dump({NOTE_ID: {"favorite": False, "last_read": self.read_at}}, f)

    def test_card_says_how_long_ago_and_keeps_the_date_for_hovering(self):
        page = self.client.get(f"/book/{BOOK_TWO}").get_data(as_text=True)
        self.assertIn('<span class="last-read">3 weeks ago</span>', page)
        self.assertIn(f'title="{shown_date(self.read_at, "%Y-%m-%d %H:%M")}"', page)
        self.assertNotIn(shown_date(self.read_at), page)

    def test_unread_card_has_no_date_to_hover(self):
        page = self.client.get(f"/book/{BOOK_ONE}").get_data(as_text=True)
        self.assertIn("mark as read", page)
        self.assertNotRegex(page, r'class="[^"]*last-read-btn[^>]*title=')

    def test_focused_view_says_how_long_ago(self):
        page = self.client.get(f"/focus/{NOTE_ID}?book_id={BOOK_TWO}", follow_redirects=True).get_data(as_text=True)
        self.assertIn("Last read 3 weeks ago.", " ".join(page.split()))


class TestNavigation(CapsuleTestCase):
    PRIMARY = ["/", "/books", "/favorites", "/due", "/digest/today", "/search"]
    MORE = ["/freeform", "/highlights_with_notes", "/tags", "/archived", "/trash", "/stats", "/settings"]

    def page(self, path):
        response = self.client.get(path)
        self.assertEqual(response.status_code, 200, path)
        nav = re.search(r"<nav[^>]*data-main-nav.*?</nav>", response.get_data(as_text=True), re.S)
        return nav.group(0)

    def current(self, path):
        links = re.findall(r'<a [^>]*aria-current="page"[^>]*>', self.page(path))
        return [re.search(r'href="([^"]+)"', link).group(1) for link in links]

    def test_marks_the_link_to_the_current_page_and_no_other(self):
        for path in self.PRIMARY + self.MORE:
            self.assertEqual(self.current(path), [path], path)

    def test_pages_within_a_section_mark_that_section(self):
        self.assertEqual(self.current(f"/book/{BOOK_TWO}"), ["/books"])
        self.assertEqual(self.current(f"/focused?book_id={BOOK_TWO}"), ["/books"])
        self.assertEqual(self.current(f"/focused?book_id={BOOK_TWO}&archived=1"), ["/archived"])
        self.assertEqual(self.current("/search?q=note"), ["/search"])
        self.assertEqual(self.current("/books?show=other"), ["/books"])

    def test_focused_view_of_all_books_marks_nothing(self):
        self.assertEqual(self.current("/focused"), [])

    def test_less_used_links_are_behind_more(self):
        nav = self.page("/")
        menu = re.search(r"<details.*?</details>", nav, re.S).group(0)
        self.assertEqual(re.findall(r'<a [^>]*href="([^"]+)"', menu), self.MORE)
        self.assertEqual(re.findall(r'<a [^>]*href="([^"]+)"', nav.replace(menu, "")), self.PRIMARY)

    def test_more_is_marked_when_the_current_page_is_inside_it(self):
        self.assertIn("data-current", re.search(r"<summary[^>]*>", self.page("/stats")).group(0))
        self.assertNotIn("data-current", re.search(r"<summary[^>]*>", self.page("/books")).group(0))


class TestLogin(CapsuleTestCase):
    def anonymous(self):
        # A new client has no cookies and no basic-auth header.
        self.client = app.test_client()

    def log_in(self, password=TEST_PASSWORD, next_url="/"):
        self.client.get("/login")  # sets the CSRF token in the session
        with self.client.session_transaction() as sess:
            token = sess["csrf_token"]
        return self.client.post(
            "/login",
            data={"username": app.config["AUTH_USERNAME"], "password": password,
                  "next": next_url, "csrf_token": token},
        )

    def test_static_files_load_without_login(self):
        # iOS fetches the home-screen icon without the app's cookies. A 401 here is why it showed "C".
        self.anonymous()
        for path in ("/static/icons/icon-180.png", "/static/icons/icon-192.png",
                     "/static/manifest.webmanifest", "/static/css/output.css"):
            response = self.client.get(path)
            self.assertEqual(response.status_code, 200, path)
            response.close()

    def test_browser_without_login_is_sent_to_login_page(self):
        self.anonymous()
        response = self.client.get("/focused", headers={"Accept": "text/html"})
        self.assertEqual(response.status_code, 302)
        self.assertIn("/login?next=/focused", response.headers["Location"])

    def test_login_page_has_autofill_fields(self):
        self.anonymous()
        response = self.client.get("/login")
        self.assertEqual(response.status_code, 200)
        self.assertIn(b'autocomplete="current-password"', response.data)
        self.assertIn(b'autocomplete="username"', response.data)

    def test_form_login_sets_session_and_works_without_basic_auth(self):
        self.anonymous()
        response = self.log_in(next_url="/books")
        self.assertEqual(response.status_code, 302)
        self.assertEqual(response.headers["Location"], "/books")
        self.assertEqual(self.client.get("/books").status_code, 200)
        self.assertEqual(self.client.get("/").status_code, 200)

    def test_wrong_password_on_form_is_rejected(self):
        self.anonymous()
        response = self.log_in(password="wrong")
        self.assertEqual(response.status_code, 401)
        self.assertEqual(self.client.get("/", headers={"Accept": "text/html"}).status_code, 302)

    def test_login_form_without_csrf_token_is_forbidden(self):
        self.anonymous()
        response = self.client.post(
            "/login", data={"username": app.config["AUTH_USERNAME"], "password": TEST_PASSWORD}
        )
        self.assertEqual(response.status_code, 403)

    def test_login_redirect_only_follows_in_app_paths(self):
        self.anonymous()
        # Browsers drop tabs and line breaks from an address, so "/\t/host" means "//host".
        for evil in ("https://example.com", "//example.com", "/\\example.com",
                     "/\t/example.com", "/\n/example.com", "/\r/example.com"):
            self.anonymous()
            response = self.log_in(next_url=evil)
            self.assertEqual(response.headers["Location"], "/", evil)

    def assert_logged_out(self):
        self.assertEqual(self.client.get("/", headers={"Accept": "text/html"}).status_code, 302)

    def test_changing_the_password_ends_old_sessions(self):
        self.anonymous()
        self.log_in()
        with mock.patch.dict(app.config, AUTH_PASSWORD="a-new-password"):
            self.assert_logged_out()

    def test_changing_the_username_ends_old_sessions(self):
        self.anonymous()
        self.log_in()
        with mock.patch.dict(app.config, AUTH_USERNAME="someone-else"):
            self.assert_logged_out()

    def test_the_session_cookie_does_not_give_away_the_password(self):
        # The cookie is signed, not encrypted: a plain hash in it could be guessed offline.
        self.anonymous()
        self.log_in()
        with self.client.session_transaction() as sess:
            stored = repr(dict(sess))
        self.assertNotIn(TEST_PASSWORD, stored)
        self.assertNotIn(hashlib.sha256(TEST_PASSWORD.encode()).hexdigest(), stored)

    def test_a_session_from_before_the_fingerprint_is_logged_out(self):
        self.anonymous()
        with self.client.session_transaction() as sess:
            sess["logged_in"] = True
        self.assert_logged_out()

    def test_logout_ends_the_session(self):
        self.anonymous()
        self.log_in()
        response = self.client.post("/logout", headers=self.csrf_headers())
        self.assertEqual(response.status_code, 302)
        self.assertEqual(response.headers["Location"], "/login")
        self.assert_logged_out()

    def test_logout_needs_the_csrf_token(self):
        self.anonymous()
        self.log_in()
        self.assertEqual(self.client.post("/logout").status_code, 403)
        self.assertEqual(self.client.get("/").status_code, 200)

    def test_pages_offer_logout(self):
        self.anonymous()
        self.log_in()
        self.assertIn(b'action="/logout"', self.client.get("/").data)
        self.client.post("/logout", headers=self.csrf_headers())
        self.assertNotIn(b'action="/logout"', self.client.get("/login").data)

    def test_basic_auth_still_works_for_scripts(self):
        self.anonymous()
        self.client.environ_base["HTTP_AUTHORIZATION"] = basic_auth_header(
            app.config["AUTH_USERNAME"], TEST_PASSWORD
        )
        self.assertEqual(self.client.get("/digest/today.txt").status_code, 200)


SUBSCRIPTION = {"endpoint": "https://push.example/abc", "keys": {"p256dh": "key", "auth": "secret"}}


class TestLoginLimit(CapsuleTestCase):
    GUESSER = "203.0.113.7"

    def guess(self, password="wrong", address=GUESSER):
        """One request with basic auth, as a script would send it."""
        return app.test_client().get("/favorites", headers={
            "Authorization": basic_auth_header(app.config["AUTH_USERNAME"], password),
            "Fly-Client-IP": address,
        })

    def form(self, password, address=GUESSER):
        client = app.test_client()
        with client.session_transaction() as sess:
            sess["csrf_token"] = "test-csrf-token"
        return client, client.post("/login", headers={"Fly-Client-IP": address}, data={
            "username": app.config["AUTH_USERNAME"], "password": password, "csrf_token": "test-csrf-token",
        })

    def fail(self, times, **kwargs):
        for _ in range(times):
            self.assertEqual(self.guess(**kwargs).status_code, 401)

    def test_after_ten_wrong_passwords_even_the_right_one_is_refused(self):
        self.fail(10)

        for password in ("wrong", TEST_PASSWORD):
            response = self.guess(password)
            self.assertEqual(response.status_code, 429)
            self.assertTrue(0 < int(response.headers["Retry-After"]) <= 15 * 60)

    def test_nine_wrong_passwords_are_still_allowed(self):
        self.fail(9)

        self.assertEqual(self.guess(TEST_PASSWORD).status_code, 200)

    def test_the_form_and_basic_auth_share_the_count(self):
        self.fail(5)
        for _ in range(5):
            self.assertEqual(self.form("wrong")[1].status_code, 401)

        _, response = self.form(TEST_PASSWORD)

        self.assertEqual(response.status_code, 429)
        self.assertIn(b"Too many wrong passwords", response.data)
        self.assertIn("Retry-After", response.headers)

    def test_other_addresses_are_not_affected(self):
        self.fail(10)

        self.assertEqual(self.guess(TEST_PASSWORD, address="198.51.100.2").status_code, 200)

    def test_an_ipv6_network_counts_as_one_address(self):
        for host in range(10):
            self.fail(1, address=f"2001:db8:1:2::{host}")

        self.assertEqual(self.guess(address="2001:db8:1:2:ffff::1").status_code, 429)
        self.assertEqual(self.guess(address="2001:db8:1:3::1").status_code, 401)

    def test_a_logged_in_browser_stays_in(self):
        client, _ = self.form(TEST_PASSWORD)
        self.fail(10)

        response = client.get("/favorites", headers={"Fly-Client-IP": self.GUESSER})

        self.assertEqual(response.status_code, 200)

    def test_the_block_ends_after_fifteen_minutes(self):
        start = time.time()
        with mock.patch("app.login_limit.time.time", return_value=start):
            self.fail(10)
        with mock.patch("app.login_limit.time.time", return_value=start + 15 * 60 + 1):
            self.assertEqual(self.guess(TEST_PASSWORD).status_code, 200)

    def test_requests_without_a_password_are_not_guesses(self):
        for _ in range(20):
            app.test_client().get("/favorites", headers={"Fly-Client-IP": self.GUESSER})

        self.assertEqual(self.guess(TEST_PASSWORD).status_code, 200)

    def test_the_fly_header_is_ignored_away_from_fly(self):
        with mock.patch.dict(app.config, TRUST_FLY_CLIENT_IP=False):
            for number in range(10):
                self.fail(1, address=f"198.51.100.{number}")

            self.assertEqual(self.guess(address="198.51.100.99").status_code, 429)

    def test_the_file_stays_small(self):
        with mock.patch("app.login_limit.MAX_ADDRESSES", 3):
            for number in range(5):
                self.fail(1, address=f"198.51.100.{number}")

        with open(self.failures_path) as f:
            self.assertEqual(list(json.load(f)), [f"198.51.100.{n}" for n in (2, 3, 4)])


class PushTestCase(CapsuleTestCase):
    def setUp(self):
        super().setUp()
        for path in (app.config["PUSH_FILE"], app.config["DIGEST_FILE"]):
            if os.path.exists(path):
                os.remove(path)

    def post(self, url, body):
        with self.client.session_transaction() as session:
            session["csrf_token"] = "token"
        return self.client.post(url, json=body, headers={"X-CSRFToken": "token"})

    def send_at(self, hour, **webpush_kwargs):
        now = datetime(2026, 3, 1, hour, 0, tzinfo=ZoneInfo("Europe/Paris"))
        with mock.patch("app.push.webpush", **webpush_kwargs) as sender, app.app_context():
            send_digest_if_due(now)
        return sender

    def test_service_worker_is_public_and_served_from_the_root(self):
        response = app.test_client().get("/sw.js")
        self.assertEqual(response.status_code, 200)
        self.assertIn("javascript", response.content_type)
        response.close()

    def test_subscribe_requires_csrf_token_and_valid_body(self):
        self.assertEqual(self.client.post("/push/subscribe", json=SUBSCRIPTION).status_code, 403)
        self.assertEqual(self.post("/push/subscribe", {"endpoint": "http://x"}).status_code, 400)
        self.assertEqual(self.post("/push/subscribe", SUBSCRIPTION).status_code, 204)

    def test_public_key_is_stable(self):
        with app.app_context():
            first = public_key()
            self.assertEqual(public_key(), first)
        self.assertEqual(len(base64.urlsafe_b64decode(first + "=")), 65)

    def test_sends_once_a_day_after_the_send_time(self):
        self.post("/push/subscribe", SUBSCRIPTION)
        self.assertEqual(self.send_at(7).call_count, 0)
        sender = self.send_at(9)
        self.assertEqual(sender.call_count, 1)
        self.assertEqual(json.loads(sender.call_args.kwargs["data"])["url"], "/digest/2026-03-01")
        self.assertEqual(self.send_at(10).call_count, 0)

    def test_failed_send_is_retried(self):
        self.post("/push/subscribe", SUBSCRIPTION)
        with self.assertLogs(app.logger, "ERROR"):
            sender = self.send_at(9, side_effect=OSError("offline"))
        self.assertEqual(sender.call_count, 1)
        self.assertEqual(self.send_at(10).call_count, 1)

    def test_gone_subscription_is_removed(self):
        self.post("/push/subscribe", SUBSCRIPTION)
        gone = WebPushException("gone", response=mock.Mock(status_code=410))
        with self.assertLogs(app.logger, "WARNING"):
            self.send_at(9, side_effect=gone)
        with app.app_context():
            self.assertIsNone(get_subscription(SUBSCRIPTION["endpoint"]))

    def test_subscribing_after_the_send_time_does_not_send_today(self):
        self.send_at(9)
        self.post("/push/subscribe", SUBSCRIPTION)
        self.assertEqual(self.send_at(10).call_count, 0)

    def test_test_notification_and_unsubscribe(self):
        self.assertEqual(self.post("/push/test", SUBSCRIPTION).status_code, 404)
        self.post("/push/subscribe", SUBSCRIPTION)
        with mock.patch("app.push.webpush") as sender:
            self.assertEqual(self.post("/push/test", SUBSCRIPTION).status_code, 204)
        self.assertEqual(sender.call_count, 1)
        self.assertEqual(self.post("/push/unsubscribe", SUBSCRIPTION).status_code, 204)
        self.assertEqual(self.post("/push/test", SUBSCRIPTION).status_code, 404)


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

    def test_archived_focused_view_with_nothing_archived(self):
        page = self.client.get(f"/focused?book_id={BOOK_ONE}&archived=1").data
        self.assertIn(b"No archived highlights", page)


class TestFreeform(CapsuleTestCase):
    def add(self, kind="book", title="Paper Book", text="From paper", notes="", tags=""):
        self.csrf_headers()
        return self.client.post("/freeform", data={
            "csrf_token": "test-csrf-token", "kind": kind, "title": title, "text": text, "notes": notes,
            "tags": tags,
        })

    def stored_tags(self):
        with app.app_context():
            return all_tags(load_state())

    def test_tags_typed_with_a_new_highlight_are_put_on_it(self):
        self.assertEqual(self.add(tags=" memory,  slow  reading ,Memory").status_code, 302)
        self.assertEqual(self.stored_tags(), ["memory", "slow reading"])
        self.assertIn("From paper", self.client.get("/tag?name=slow reading").get_data(as_text=True))

    def test_vocabulary_keeps_its_tag_beside_typed_ones(self):
        self.add(kind="other", title="Vocabulary", tags="latin")
        self.assertEqual(self.stored_tags(), ["latin", "vocabulary"])

    def test_too_long_a_tag_saves_nothing_and_keeps_what_was_typed(self):
        response = self.add(tags="x" * 51)
        self.assertEqual(response.status_code, 400)
        self.assertIn("x" * 51, response.get_data(as_text=True))
        self.assertNotIn("From paper", self.client.get("/search?q=paper").get_data(as_text=True).split("<main")[1]
                         .replace('value="paper"', ""))
        self.assertEqual(self.stored_tags(), [])

    def edit(self, annot_id, tags, title="Paper Book"):
        self.csrf_headers()
        return self.client.post(f"/freeform/{annot_id}/edit", data={
            "csrf_token": "test-csrf-token", "kind": "book", "title": title, "text": "From paper",
            "notes": "", "tags": tags,
        })

    def add_tagged(self, tags, **fields):
        self.add(tags=tags, **fields)
        with app.app_context():
            return next(iter(load_state()))

    def test_the_edit_page_starts_with_the_highlights_tags(self):
        annot_id = self.add_tagged("memory, slow reading")
        html = self.client.get(f"/freeform/{annot_id}/edit").get_data(as_text=True)
        self.assertRegex(html, r'id="freeform-tags"[^>]*value="memory, slow reading"')

    def test_editing_adds_removes_and_respells_tags(self):
        annot_id = self.add_tagged("memory, latin")
        self.assertEqual(self.edit(annot_id, "Memory, reading").status_code, 302)
        # "latin" is gone; "memory" is one tag, spelled as first written.
        self.assertEqual(self.stored_tags(), ["memory", "reading"])

    def test_emptying_the_field_removes_every_tag(self):
        annot_id = self.add_tagged("memory")
        self.edit(annot_id, "")
        self.assertEqual(self.stored_tags(), [])

    def test_editing_with_too_long_a_tag_changes_nothing(self):
        annot_id = self.add_tagged("memory")
        self.assertEqual(self.edit(annot_id, "x" * 51, title="Other Title").status_code, 400)
        self.assertEqual(self.stored_tags(), ["memory"])
        self.assertNotIn("Other Title", self.client.get("/freeform").get_data(as_text=True))

    def test_moving_to_vocabulary_on_edit_keeps_typed_tags(self):
        annot_id = self.add_tagged("latin")
        self.edit(annot_id, "latin", title="Vocabulary")
        self.assertEqual(self.stored_tags(), ["latin", "vocabulary"])

    def only_collection(self):
        with app.app_context():
            ((book_id, collection),) = get_freeform_annotations().items()
        return book_id, collection

    def test_added_highlight_shows_up_in_the_shared_views(self):
        self.assertEqual(self.add(notes="margin").status_code, 302)
        book_id, collection = self.only_collection()
        self.assertLess(book_id, 0)
        highlight_id = collection["annotations"][0]["id"]
        for url in ("/freeform", f"/book/{book_id}", f"/focused?book_id={book_id}",
                    "/search?q=paper", "/search?book=Paper+Book", "/highlights_with_notes"):
            response = self.get_unmarked(url)
            self.assertEqual(response.status_code, 200, url)
            self.assertIn(b"From paper", response.data, url)
        with app.app_context():
            self.assertEqual(get_review_stats()["total"], 7)
            self.assertIn(highlight_id, [a["id"] for a in get_focus_sequence()])

    def test_adding_keeps_the_type_and_title_for_the_next_passage(self):
        self.csrf_headers()
        page = self.client.post("/freeform", follow_redirects=True, data={
            "csrf_token": "test-csrf-token", "kind": "other", "title": "Salt & Pepper #2",
            "text": "From paper", "notes": "margin",
        }).get_data(as_text=True)
        form = page.split('<form method="post" action="/freeform#"')[1].split("</form>")[0]
        self.assertIn('<option value="other" selected>', form)
        self.assertIn('value="Salt &amp; Pepper #2"', form)
        self.assertNotIn("From paper", form)
        self.assertNotIn("margin", form)

    def test_a_source_shows_where_the_chapter_name_would(self):
        with app.app_context():
            add_highlight("other", "Essays", "Filed", highlight_id="ff-src", source="On Gambling")
        for url in ("/freeform", "/focused?book_id=" + str(self.only_collection()[0])):
            self.assertIn(b"On Gambling", self.client.get(url).data, url)

    def test_a_file_from_before_sources_still_loads_and_gains_the_column(self):
        with contextlib.closing(sqlite3.connect(self.freeform_path)) as conn, conn:
            conn.executescript("""
                DROP TABLE IF EXISTS highlights; DROP TABLE IF EXISTS collections;
                CREATE TABLE collections (id INTEGER PRIMARY KEY, kind TEXT NOT NULL,
                                          title TEXT NOT NULL, UNIQUE (kind, title));
                CREATE TABLE highlights (id TEXT PRIMARY KEY, collection_id INTEGER NOT NULL,
                                         text TEXT NOT NULL, notes TEXT, timestamp REAL NOT NULL);
                INSERT INTO collections VALUES (1, 'other', 'Essays');
                INSERT INTO highlights VALUES ('ff-old', 1, 'Old one', NULL, 1.0);
            """)
        self.assertIn(b"Old one", self.client.get("/freeform").data)
        with app.app_context():
            add_highlight("other", "Essays", "New one", source="On Gambling")
        page = self.client.get("/freeform").data
        for part in (b"Old one", b"New one", b"On Gambling"):
            self.assertIn(part, page)

    def test_favorite_and_archive_work_on_freeform_highlights(self):
        self.add()
        highlight_id = self.only_collection()[1]["annotations"][0]["id"]
        self.client.post(f"/toggle_favorite/{highlight_id}", headers=self.csrf_headers())
        self.assertIn(b"From paper", self.client.get("/favorites").data)
        self.client.post(f"/toggle_archived/{highlight_id}", headers=self.csrf_headers())
        self.assertNotIn(b"From paper", self.client.get("/freeform").data)
        self.assertIn(b"From paper", self.client.get("/archived").data)

    def test_edit_moves_highlight_and_drops_the_empty_collection(self):
        self.add()
        highlight_id = self.only_collection()[1]["annotations"][0]["id"]
        url = f"/freeform/{highlight_id}/edit"
        self.assertIn(b"From paper", self.client.get(url).data)
        self.client.post(url, data={
            "csrf_token": "test-csrf-token", "kind": "other", "title": "Ideas", "text": "Changed",
        })
        collection = self.only_collection()[1]
        self.assertEqual((collection["kind"], collection["book_title"]), ("other", "Ideas"))
        self.assertEqual([(a["id"], a["text"]) for a in collection["annotations"]], [(highlight_id, "Changed")])

    def delete(self, highlight_id, token="test-csrf-token"):
        self.csrf_headers()
        return self.client.post(f"/freeform/{highlight_id}/delete", data={"csrf_token": token})

    def test_delete_takes_the_highlight_out_of_its_collection(self):
        self.add()
        self.add(text="Keep this one")
        ids = {a["text"]: a["id"] for a in self.only_collection()[1]["annotations"]}
        gone, kept = ids["From paper"], ids["Keep this one"]
        for highlight_id in (gone, kept):
            self.client.post(f"/toggle_favorite/{highlight_id}", headers=self.csrf_headers())

        response = self.delete(gone)

        self.assertEqual((response.status_code, response.location), (302, "/freeform"))
        self.assertEqual([a["id"] for a in self.only_collection()[1]["annotations"]], [kept])

    def test_deleting_the_last_highlight_drops_the_collection(self):
        self.add()
        highlight_id = self.only_collection()[1]["annotations"][0]["id"]
        self.delete(highlight_id)
        with app.app_context():
            self.assertEqual(get_freeform_annotations(), {})
        self.assertNotIn(b"Paper Book", self.client.get("/books").data)

    def test_only_a_post_with_the_token_deletes(self):
        self.add()
        highlight_id = self.only_collection()[1]["annotations"][0]["id"]
        page = self.client.get(f"/freeform/{highlight_id}/edit").get_data(as_text=True)
        self.assertIn(f'action="/freeform/{highlight_id}/delete"', page)
        self.assertEqual(self.delete(highlight_id, token="wrong").status_code, 403)
        self.assertEqual(self.client.get(f"/freeform/{highlight_id}/delete").status_code, 405)
        self.assertEqual(self.delete("ff-missing").status_code, 404)
        self.assertEqual(len(self.only_collection()[1]["annotations"]), 1)

    def test_books_page_shows_books_or_other_items(self):
        self.add()
        self.add(kind="other", title="Recipes", text="Salt early")
        books = self.client.get("/books").data.split(b'id="books-list"')[1]
        self.assertIn(b"Paper Book", books)
        self.assertIn(b"Book One", books)
        self.assertNotIn(b"Recipes", books)
        others = self.client.get("/books?show=other").data.split(b'id="books-list"')[1]
        self.assertIn(b"Recipes", others)
        self.assertNotIn(b"Book One", others)
        with app.app_context():
            self.assertNotIn("Recipes", [b["book_title"] for b in get_recent_books()])

    def test_missing_fields_and_csrf_are_rejected(self):
        self.assertEqual(self.add(text="  ").status_code, 400)
        self.assertEqual(self.add(kind="nope").status_code, 400)
        self.assertEqual(self.client.post("/freeform", data={"kind": "book"}).status_code, 403)
        self.assertEqual(self.client.get("/freeform/ff-missing/edit").status_code, 404)
        with app.app_context():
            self.assertEqual(get_freeform_annotations(), {})

    def test_seed_is_applied_once(self):
        path = os.path.join(self._tmpdir.name, "seed.json")
        with open(path, "w") as f:
            json.dump({"freeform": [{"id": "ff-rw-1", "kind": "book", "title": "Old Book",
                                     "text": "Seeded", "notes": None, "timestamp": 1.0}],
                       "favorites": ["ff-rw-1", NOTE_ID]}, f)
        with app.app_context():
            self.assertEqual(apply_seed(path), (1, 2))
            toggle_favorite(NOTE_ID)  # the owner unfavorites it afterwards
            self.assertEqual(apply_seed(path), (1, 0))
            self.assertFalse(is_favorite(NOTE_ID))
            self.assertTrue(is_favorite("ff-rw-1"))
        self.assertEqual(len(self.only_collection()[1]["annotations"]), 1)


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


class TestRowIdMigration(CapsuleTestCase):
    """State and digests written before highlights were keyed by annot_id."""

    def write_old_files(self):
        with open(self.state_path, "w") as f:
            json.dump({"5": {"favorite": True, "last_read": None},
                       "999": {"favorite": True, "last_read": 1.0}}, f)
        with open(self.digest_path, "w") as f:
            json.dump({"2026-01-02": [4, 999, 6]}, f)

    def tearDown(self):
        backup = self.state_path + ".before-annot-id"
        if os.path.exists(backup):
            os.remove(backup)

    def test_row_ids_become_annot_ids_and_unmatched_keys_are_kept(self):
        self.write_old_files()
        self.assertIn(b"Favorited highlight", self.client.get("/favorites").data)
        with app.app_context():
            self.assertEqual(set(load_state()), {FAVORITE_ID, "row:999"})
            self.assertEqual(load_digests()["2026-01-02"], [NOTE_ID, THIRD_BOOK_ID])
        with open(self.state_path + ".before-annot-id") as f:
            self.assertIn("999", json.load(f))

    def test_state_follows_a_highlight_when_calibre_renumbers_its_row(self):
        self.client.post(f"/toggle_favorite/{FAVORITE_ID}", headers=self.csrf_headers())
        renumbered = os.path.join(self._tmpdir.name, "renumbered.db")
        create_database(renumbered)
        with sqlite3.connect(renumbered) as conn:
            conn.execute("UPDATE annotations SET id = id + 100")
        with database_at(renumbered):
            self.assertIn(b"Favorited highlight", self.client.get("/favorites").data)

    def test_posting_a_row_id_is_refused(self):
        response = self.client.post("/toggle_favorite/5", headers=self.csrf_headers())
        self.assertEqual(response.status_code, 404)
        with app.app_context():
            self.assertEqual(load_state(), {})


if __name__ == "__main__":
    unittest.main()
