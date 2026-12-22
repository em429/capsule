"""Queries, the shape of a highlight, and how the state file is used."""
import unittest
import json
import os
import sqlite3
import threading
from collections import Counter
from unittest import mock

from app import app, utils
from app.models import highlights, lists, tags
from app.freeform import add_highlight
from app.models.books import get_book_annotations, get_books_with_annotations, get_recent_books
from app.models.db import get_db_connection
from app.models.digest import get_or_create_digest
from app.models.lists import get_favorited_annotations, get_focus_sequence, get_freeform_annotations
from app.models.reviewing import get_due_annotations, get_flashback_annotations, get_random_annotations
from app.utils import (
    add_tags,
    digest_today,
    is_favorite,
    load_state,
    toggle_archived,
    toggle_favorite,
    update_last_read,
)
from tests.helpers import (
    BOOK_ONE,
    BOOK_TWO,
    CapsuleTestCase,
    EMPTY_TEXT_ID,
    FAVORITE_ID,
    FLASHBACK_IDS,
    NOTE_ID,
    THIRD_BOOK_ID,
    _annot_data,
    _uid,
    create_database,
    database_at,
)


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
                "archived": first(lists.get_archived_annotations()),
                "freeform": first(get_freeform_annotations()),
                "notes": first(lists.get_highlights_with_notes()),
                "tag": first(tags.get_tagged_annotations("theme")[1]),
                "search": lists.search_annotations("note")[0],
                "due": get_due_annotations()[1][0],
                "single": highlights.get_highlight_source(NOTE_ID),
            }

        for view, annotation in found.items():
            with self.subTest(view=view):
                extra = {"calibre_note"} if view == "single" else set()
                self.assertEqual(set(annotation), self.KEYS | extra)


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
            with mock.patch("app.models.lists.load_state", wraps=load_state) as spy:
                get_focus_sequence()
                get_favorited_annotations()
        self.assertEqual(spy.call_count, 2)  # once per query, not once per row

    def test_queries_close_their_connections(self):
        opened = []

        def tracking_connection():
            conn = get_db_connection()
            opened.append(conn)
            return conn

        with mock.patch("app.models.db.get_db_connection", side_effect=tracking_connection), \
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

    def test_a_write_is_seen_by_the_rest_of_the_request(self):
        with app.test_request_context():
            self.assertTrue(load_state()[FAVORITE_ID]["favorite"])
            toggle_favorite(FAVORITE_ID)
            self.assertFalse(load_state()[FAVORITE_ID]["favorite"])


if __name__ == "__main__":
    unittest.main()
