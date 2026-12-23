"""tools/embed_related.py, with a stand-in for the model."""
import contextlib
import io
import os
import sqlite3
import tempfile
import unittest
from contextlib import closing
from importlib.util import find_spec
from pathlib import Path
from unittest import mock

from app import app, meaning
from app.freeform import add_highlight, trash_calibre_highlight
from tests.helpers import BOOK_ONE, BOOK_TWO, EMPTY_TEXT_ID, NOTE_ID, THIRD_BOOK_ID, CapsuleTestCase, _uid
from tools import embed_related


class TestReadHighlights(CapsuleTestCase):
    def test_has_what_the_app_has_once_each(self):
        with app.app_context():
            added = add_highlight(kind="other", title="Sayings", text="A saying.", notes="")
            trash_calibre_highlight(THIRD_BOOK_ID)
        with closing(sqlite3.connect(self.db_path)) as conn, conn:
            # Another user's copy of a highlight.
            conn.execute("INSERT INTO annotations (annot_id, book, timestamp, annot_data)"
                         " SELECT annot_id, book, timestamp, annot_data FROM annotations WHERE annot_id = ?",
                         (NOTE_ID,))

        ids = [row[0] for row in embed_related.read_highlights(self.db_path, self.freeform_path)]

        self.assertEqual(ids, sorted(ids))
        self.assertEqual(ids.count(NOTE_ID), 1)
        self.assertIn(added, ids)
        self.assertNotIn(THIRD_BOOK_ID, ids)
        self.assertNotIn(EMPTY_TEXT_ID, ids)
        self.assertEqual(app.config["DB_PATH"], self.db_path)


@unittest.skipUnless(find_spec("numpy"), "needs requirements-related.txt")
class TestEmbedRelated(unittest.TestCase):
    ROWS = [("a", BOOK_ONE, "north"), ("b", BOOK_TWO, "north-east"), ("c", BOOK_TWO, "east"),
            ("d", BOOK_ONE, "north too")]
    VECTORS = {"north": (0, 1), "north-east": (0.6, 0.8), "east": (1, 0), "north too": (0, 1),
               "south": (0, -1)}

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.out, self.cache = self.tmp / "related.db", self.tmp / "embeddings.db"
        self.embedded = []

    def embed(self, text):
        self.embedded.append(text)
        return self.VECTORS[text]

    def run_tool(self, rows):
        matrix, made = embed_related.vectors(rows, self.cache, lambda: self.embed, log=lambda line: None)
        return made, embed_related.write(self.out, embed_related.neighbour_rows(rows, matrix))

    def nearest(self, annotation_id, text):
        with closing(sqlite3.connect(self.out)) as conn:
            return meaning.nearest(conn, annotation_id, text)

    def test_lists_the_closest_from_other_books_in_order(self):
        self.run_tool(self.ROWS)

        self.assertEqual(self.nearest("a", "north"), ["b", "c"])
        self.assertEqual(self.nearest("c", "east"), ["a", "d"])
        self.assertIsNone(self.nearest("a", "edited since"))
        self.assertIsNone(self.nearest("missing", "north"))

    def test_only_new_or_edited_highlights_go_through_the_model(self):
        self.run_tool(self.ROWS)
        self.embedded.clear()

        made, wrote = self.run_tool([*self.ROWS[:3], ("d", BOOK_ONE, "south")])

        self.assertEqual((made, wrote, self.embedded), (1, True, ["south"]))

    def test_a_run_with_nothing_new_leaves_the_file_and_does_not_load_the_model(self):
        self.run_tool(self.ROWS)
        before = os.stat(self.out).st_mtime_ns

        matrix, made = embed_related.vectors(self.ROWS, self.cache, self.fail)
        wrote = embed_related.write(self.out, embed_related.neighbour_rows(self.ROWS, matrix))

        self.assertEqual((made, wrote, os.stat(self.out).st_mtime_ns), (0, False, before))

    def test_without_its_packages_it_says_so_and_succeeds(self):
        output = io.StringIO()
        with mock.patch("importlib.util.find_spec", return_value=None), contextlib.redirect_stdout(output):
            status = embed_related.main(["--db", str(self.tmp / "metadata.db")])

        self.assertEqual(status, 0)
        self.assertIn("requirements-related.txt", output.getvalue())


class TestModelDownload(unittest.TestCase):
    def test_a_file_that_does_not_match_its_checksum_is_not_kept(self):
        with tempfile.TemporaryDirectory() as tmp, \
                mock.patch("urllib.request.urlopen", return_value=io.BytesIO(b"something else")):
            with self.assertRaisesRegex(RuntimeError, "checksum"):
                embed_related.fetch_model(Path(tmp), log=lambda line: None)
            self.assertEqual(os.listdir(tmp), [])


if __name__ == "__main__":
    unittest.main()
