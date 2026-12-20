import base64
import json
import os
import sqlite3
import tempfile
import threading
import unittest
from contextlib import contextmanager
from datetime import datetime, timedelta
from unittest import mock

from app import app
from app.models import (
    get_random_annotations,
    get_books_with_annotations,
    get_book_annotations,
    get_favorited_annotations,
    get_all_annotations,
    get_db_connection,
    get_recent_books,
    get_flashback_annotations,
    years_before,
)
from app.utils import is_favorite, load_state, to_datetime, toggle_favorite, update_last_read

# Fixture library (mirrors the Calibre tables the app queries).
BOOK_ONE, BOOK_TWO, BOOK_THREE = 1, 2, 3
FLASHBACK_IDS = (1, 2, 3)      # one highlight per flashback year, all in BOOK_ONE
NOTE_ID = 4                    # has a note, BOOK_TWO
FAVORITE_ID = 5                # the only highlight favorited in some tests
THIRD_BOOK_ID = 6
EMPTY_TEXT_ID = 7              # highlighted_text is '' and must never appear

SCHEMA = """
CREATE TABLE books (id INTEGER PRIMARY KEY, title TEXT NOT NULL);
CREATE TABLE annotations (
    id INTEGER PRIMARY KEY,
    book INTEGER NOT NULL REFERENCES books(id),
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
    if with_rows:
        rows = [
            (1, BOOK_ONE, days_ago(365), _annot_data("Flashback one year ago")),
            (2, BOOK_ONE, days_ago(365 * 2), _annot_data("Flashback two years ago")),
            (3, BOOK_ONE, days_ago(365 * 3), _annot_data("Flashback three years ago")),
            (NOTE_ID, BOOK_TWO, days_ago(10), _annot_data("Highlight with a note", notes="A note")),
            (FAVORITE_ID, BOOK_TWO, days_ago(5), _annot_data("Favorited highlight")),
            (THIRD_BOOK_ID, BOOK_THREE, days_ago(20), _annot_data("Third book highlight")),
            (EMPTY_TEXT_ID, BOOK_THREE, days_ago(1), _annot_data("")),
        ]
        conn.executemany(
            "INSERT INTO annotations (id, book, timestamp, annot_data) VALUES (?, ?, ?, ?)",
            rows,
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


class CapsuleTestCase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._tmpdir = tempfile.TemporaryDirectory()
        cls.db_path = os.path.join(cls._tmpdir.name, "metadata.db")
        cls.state_path = os.path.join(cls._tmpdir.name, "state.json")
        create_database(cls.db_path)
        cls._saved = {key: app.config[key] for key in ("DB_PATH", "STATE_FILE", "AUTH_PASSWORD")}
        app.config.update(
            DB_PATH=cls.db_path,
            STATE_FILE=cls.state_path,
            AUTH_PASSWORD=TEST_PASSWORD,
            TESTING=True,
        )

    @classmethod
    def tearDownClass(cls):
        app.config.update(cls._saved)
        cls._tmpdir.cleanup()

    def setUp(self):
        # Every test starts with no favorites or read marks.
        if os.path.exists(self.state_path):
            os.remove(self.state_path)
        self.client = app.test_client()
        self.client.environ_base["HTTP_AUTHORIZATION"] = basic_auth_header(
            app.config["AUTH_USERNAME"], TEST_PASSWORD
        )

    def csrf_headers(self):
        # Puts a known token in the test client's session and returns the header that sends it.
        with self.client.session_transaction() as sess:
            sess["csrf_token"] = "test-csrf-token"
        return {"X-CSRFToken": "test-csrf-token"}

    def apply_filters(self, favorite_filter, read_filter):
        return self.client.post(
            "/apply_filters",
            data={"favorite_filter": favorite_filter, "read_filter": read_filter},
            headers=self.csrf_headers(),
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
        self.assertIn(b"All books with highlights", response.data)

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
        self.assertEqual(data["display"], to_datetime(data["new_timestamp"]))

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
            self.assertEqual(self.client.get("/").status_code, 503)
        finally:
            app.config["AUTH_PASSWORD"] = saved

    def test_pages_embed_csrf_token(self):
        response = self.client.get("/")
        self.assertIn(b'name="csrf-token"', response.data)

    def test_apply_filters_rejects_get(self):
        response = self.client.get("/apply_filters?favorite_filter=favorites&read_filter=off")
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
        self.assertIn(b'id="nextHighlight"', response.data)

    def test_focused_view_with_no_highlights_shows_message(self):
        empty_path = os.path.join(self.__class__._tmpdir.name, "empty.db")
        create_database(empty_path, with_rows=False)
        with database_at(empty_path):
            response = self.client.get("/focused")
        self.assertEqual(response.status_code, 200)
        self.assertIn(b"No highlights to show", response.data)

    def test_focused_view_with_filter_matching_nothing_shows_message(self):
        self.apply_filters("favorites", "off")
        response = self.client.get(f"/focused?book_id={BOOK_ONE}")
        self.assertEqual(response.status_code, 200)
        self.assertIn(b"No highlights to show", response.data)

    def test_filters_apply_to_focused_view(self):
        with app.app_context():
            toggle_favorite(FAVORITE_ID)
        self.apply_filters("favorites", "off")
        response = self.client.get(f"/focused?book_id={BOOK_TWO}")
        self.assertEqual(response.status_code, 200)
        self.assertIn(b"1 / 1", response.data)
        self.assertIn(b"Favorited highlight", response.data)

    def test_search_route_matches_highlights_case_insensitively(self):
        response = self.client.get("/search?q=THIRD+BOOK")
        self.assertEqual(response.status_code, 200)
        self.assertIn(b"Third book highlight", response.data)
        self.assertIn(b"1 result", response.data)
        self.assertNotIn(b"Favorited highlight", response.data)

    def test_search_route_matches_notes(self):
        response = self.client.get("/search?q=a+note")
        self.assertEqual(response.status_code, 200)
        self.assertIn(b"Highlight with a note", response.data)

    def test_search_route_without_query_shows_form_only(self):
        response = self.client.get("/search")
        self.assertEqual(response.status_code, 200)
        self.assertIn(b'name="q"', response.data)
        self.assertNotIn(b"result", response.data)

    def test_search_route_no_match_message(self):
        response = self.client.get("/search?q=zzznothing")
        self.assertIn(b"No highlights or notes match that search.", response.data)

    def test_search_wildcards_are_literal(self):
        response = self.client.get("/search?q=%25")  # a bare "%"
        self.assertEqual(response.status_code, 200)
        self.assertIn(b"0 results", response.data)

    def test_search_book_filter_limits_results(self):
        response = self.client.get("/search?q=highlight&book=Book+Two")
        self.assertEqual(response.status_code, 200)
        self.assertIn(b"Favorited highlight", response.data)
        self.assertIn(b"Highlight with a note", response.data)
        self.assertNotIn(b"Third book highlight", response.data)
        self.assertIn(b"2 results", response.data)

    def test_search_book_title_match_ignores_case(self):
        response = self.client.get("/search?book=book+three")
        self.assertIn(b"Third book highlight", response.data)
        self.assertNotIn(b"Favorited highlight", response.data)

    def test_search_book_alone_lists_its_highlights(self):
        response = self.client.get("/search?book=Book+Two")
        self.assertIn(b"Favorited highlight", response.data)
        self.assertIn(b"Highlight with a note", response.data)
        self.assertNotIn(b"Third book highlight", response.data)

    def test_search_unknown_book_shows_message(self):
        response = self.client.get("/search?q=highlight&book=Nowhere")
        self.assertIn(b'No book titled "Nowhere"', response.data)
        self.assertNotIn(b"Favorited highlight", response.data)

    def test_search_page_lists_books_for_autocomplete(self):
        response = self.client.get("/search")
        self.assertIn(b'<option value="Book Two">', response.data)
        self.assertIn(b'<option value="Book Three">', response.data)

    def test_search_read_filter_applies(self):
        with app.app_context():
            update_last_read(THIRD_BOOK_ID)
        self.apply_filters("off", "read")
        response = self.client.get("/search?q=highlight")
        self.assertIn(b"Third book highlight", response.data)
        self.assertNotIn(b"Favorited highlight", response.data)

    def test_search_applies_filters(self):
        with app.app_context():
            toggle_favorite(FAVORITE_ID)
        self.apply_filters("favorites", "off")
        response = self.client.get("/search?q=highlight")
        self.assertIn(b"Favorited highlight", response.data)
        self.assertNotIn(b"Third book highlight", response.data)
        self.apply_filters("off", "off")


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
            "INSERT INTO annotations (id, book, timestamp, annot_data) VALUES (?, ?, ?, ?)",
            [(i, BOOK_ONE, 1.0, _annot_data(f"Filler {i}")) for i in range(100, 1400)],
        )
        conn.commit()
        conn.close()

        with database_at(large_path), app.app_context():
            toggle_favorite(1250)
            annotations = get_random_annotations(favorite_filter=True)
        self.assertEqual([a["id"] for a in annotations], [1250])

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

    def test_get_all_annotations(self):
        with app.app_context():
            annotations = get_all_annotations()
        self.assertEqual(len(annotations), 6)  # the empty-text highlight is excluded
        for annotation in annotations:
            for key in ("id", "text", "timestamp", "book_id", "book_title"):
                self.assertIn(key, annotation)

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


class TestPerformanceAndResources(CapsuleTestCase):
    def test_list_query_reads_state_file_once(self):
        with app.app_context():
            toggle_favorite(FAVORITE_ID)
            with mock.patch("app.models.load_state", wraps=load_state) as spy:
                get_all_annotations()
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


class TestDates(unittest.TestCase):
    def test_years_before_plain_date(self):
        self.assertEqual(years_before(datetime(2026, 12, 20), 1), datetime(2025, 12, 20))

    def test_years_before_leap_day_to_non_leap_year(self):
        self.assertEqual(years_before(datetime(2028, 2, 29), 1), datetime(2027, 2, 28))

    def test_years_before_leap_day_to_leap_year(self):
        self.assertEqual(years_before(datetime(2028, 2, 29), 4), datetime(2024, 2, 29))


if __name__ == "__main__":
    unittest.main()
