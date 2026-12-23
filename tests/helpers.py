"""The fixture library and the base test case. No tests of its own."""
import base64
import json
import os
import re
import sqlite3
import tempfile
import unittest
from contextlib import contextmanager
from datetime import datetime, timedelta
from unittest import mock
from zoneinfo import ZoneInfo

from app import app
from app.push import send_digest_if_due
from app.utils import to_datetime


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
        cls._saved = {key: app.config[key] for key in ("DB_PATH", "STATE_FILE", "DIGEST_FILE", "PUSH_FILE", "FREEFORM_DB", "CONTEXT_DB", "RELATED_DB", "AUTH_PASSWORD", "LOGIN_FAILURES_FILE", "TRUST_FLY_CLIENT_IP", "SETTINGS_FILE")}
        app.config.update(
            DB_PATH=cls.db_path,
            STATE_FILE=cls.state_path,
            DIGEST_FILE=cls.digest_path,
            FREEFORM_DB=cls.freeform_path,
            CONTEXT_DB=os.path.join(cls._tmpdir.name, "context.db"),
            RELATED_DB=os.path.join(cls._tmpdir.name, "meaning.db"),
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
                     app.config["SETTINGS_FILE"], app.config["RELATED_DB"]):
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


SUBSCRIPTION = {"endpoint": "https://push.example/abc", "keys": {"p256dh": "key", "auth": "secret"}}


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
