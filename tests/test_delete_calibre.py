"""Highlights from Calibre can be trashed too. Deleting one for good hides it at once; the
next deploy deletes it from the library, through tools/delete_from_calibre.py."""
import contextlib
import io
import json
import os
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from app import app
from app.utils import load_state
from tests.test_app import BOOK_TWO, FAVORITE_ID, NOTE_ID, create_database
from tests.test_trash import DAY, TrashTestCase
from tools import delete_from_calibre
from tools.import_readwise import CALIBRE_DEBUG


class TestCalibreTrash(TrashTestCase):
    def library_text(self, annot_id):
        with contextlib.closing(sqlite3.connect(self.db_path)) as conn:
            return [row[0] for row in conn.execute(
                "SELECT JSON_EXTRACT(annot_data, '$.highlighted_text') FROM annotations WHERE annot_id = ?",
                (annot_id,))]

    def move(self, annot_id):
        return self.post(f"/trash/add/{annot_id}")

    def test_a_trashed_highlight_is_hidden_and_the_library_is_not_written(self):
        before = Path(self.db_path).read_bytes()
        self.assertEqual(self.move(NOTE_ID).status_code, 200)
        for url in (f"/book/{BOOK_TWO}", "/highlights_with_notes", "/search?q=note"):
            with self.subTest(url=url):
                self.assertNotIn("Highlight with a note", self.page(url))
        self.assertEqual(self.client.get(f"/focused?annotation_id={NOTE_ID}").status_code, 404)
        self.assertIn("Highlight with a note", self.page())
        self.assertIn("A note", self.page())
        self.assertEqual(Path(self.db_path).read_bytes(), before)

    def test_restore_brings_back_the_highlight_and_its_data(self):
        self.favorite(NOTE_ID)
        self.move(NOTE_ID)
        self.assertEqual(self.post(f"/trash/{NOTE_ID}/restore").status_code, 302)
        self.assertIn("Highlight with a note", self.page("/favorites"))
        self.assertNotIn("Highlight with a note", self.page())

    def test_delete_for_good_keeps_it_hidden_and_queues_it_for_calibre(self):
        self.favorite(NOTE_ID)
        self.move(NOTE_ID)
        self.assertRegex(self.page(), r'data-confirm="[^"]*Calibre library at the next deploy')
        self.assertEqual(self.post(f"/trash/{NOTE_ID}/delete").status_code, 302)

        self.assertNotIn("Highlight with a note", self.page(f"/book/{BOOK_TWO}"))
        page = self.page()
        self.assertNotIn("Highlight with a note", page)
        self.assertIn("1 highlight will be deleted from Calibre at the next deploy", page)
        self.assertEqual(self.post(f"/trash/{NOTE_ID}/restore").status_code, 404)
        with app.app_context():
            self.assertNotIn(NOTE_ID, load_state())
        with contextlib.closing(sqlite3.connect(self.freeform_path)) as conn:
            self.assertEqual(delete_from_calibre.purged_ids(self.freeform_path), [NOTE_ID])

    def test_the_old_sweep_counts_books_of_both_kinds_and_warns_about_calibre(self):
        self.move(NOTE_ID)
        self.move(FAVORITE_ID)
        self.trash(self.make("typed"), days_ago=31)
        with contextlib.closing(sqlite3.connect(self.freeform_path)) as conn, conn:
            conn.execute("UPDATE calibre_trash SET deleted_at = ?", (time.time() - 31 * DAY,))
        page = self.page()
        self.assertRegex(page, r"3 highlights trashed more than 30 days ago, across \d books?\?")
        self.assertIn("2 of them will also be deleted from your Calibre library", page)

    def test_only_a_highlight_that_exists_can_be_trashed(self):
        self.assertEqual(self.move("no-such-id").status_code, 404)
        self.assertEqual(self.move("4").status_code, 404)  # a row id
        self.assertEqual(self.post(f"/trash/add/{NOTE_ID}", token="wrong").status_code, 403)
        self.move(NOTE_ID)
        self.assertEqual(self.move(NOTE_ID).status_code, 404)

    def test_every_card_offers_delete_and_asks_first(self):
        self.make("typed")
        for url in (f"/book/{BOOK_TWO}", "/freeform", f"/focused?annotation_id={NOTE_ID}"):
            with self.subTest(url=url):
                # The button is in the menu every card is filled from; the card says which highlight.
                html = self.page(url)
                self.assertRegex(html, r"<details data-menu data-card-menu data-annotation-id=")
                self.assertIn('class="delete-btn ', html[html.index('<template id="card-menu-template">'):])

    def test_the_edit_page_asks_before_trashing(self):
        typed = self.make("typed")
        self.assertRegex(self.page(f"/freeform/{typed}/edit"),
                         rf'action="/freeform/{typed}/delete"[^>]*data-confirm="[^"]*trash')


class ToolTestCase(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.freeform = self.tmp / "freeform.db"
        self.backups = self.tmp / "backups"

    def queue(self, *ids, purged=1):
        with contextlib.closing(sqlite3.connect(self.freeform)) as conn, conn:
            conn.execute("CREATE TABLE IF NOT EXISTS calibre_trash "
                         "(annot_id TEXT PRIMARY KEY, deleted_at REAL, purged INTEGER)")
            conn.executemany("INSERT INTO calibre_trash VALUES (?, 1.0, ?)", [(i, purged) for i in ids])

    def run_tool(self, library, *extra, running=False):
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.object(delete_from_calibre, "_calibre_is_running", return_value=running), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            status = delete_from_calibre.main([
                "--library", str(library), "--freeform", str(self.freeform),
                "--backups", str(self.backups), *extra])
        return status, out.getvalue() + err.getvalue()


class TestDeleteTool(ToolTestCase):
    def setUp(self):
        super().setUp()
        self.library = self.tmp / "metadata.db"
        create_database(str(self.library))

    def test_nothing_queued_touches_nothing(self):
        self.queue(NOTE_ID, purged=0)  # only trashed
        status, _ = self.run_tool(self.library, "--calibre-debug", "/nonexistent")
        self.assertEqual(status, 0)
        self.assertFalse(self.backups.exists())

    def test_no_freeform_file_is_fine(self):
        self.assertEqual(self.run_tool(self.library, "--calibre-debug", "/nonexistent")[0], 0)
        self.assertFalse(self.freeform.exists())

    def test_waits_while_calibre_is_running(self):
        self.queue(NOTE_ID)
        status, said = self.run_tool(self.library, "--calibre-debug", "/nonexistent", running=True)
        self.assertEqual(status, 1)
        self.assertIn("Calibre is running", said)
        self.assertFalse(self.backups.exists())


@unittest.skipUnless(os.path.exists(CALIBRE_DEBUG), "Calibre isn't installed")
class TestDeleteWithCalibre(ToolTestCase):
    """Against a real, throwaway Calibre library."""

    def setUp(self):
        super().setUp()
        self.library = self.tmp / "library"
        self.library.mkdir()
        script = self.tmp / "make.py"
        script.write_text(
            "import sys\n"
            "from calibre.db.legacy import LibraryDatabase\n"
            "from calibre.ebooks.metadata.book.base import Metadata\n"
            "db = LibraryDatabase(sys.argv[-1]).new_api\n"
            "book = db.create_book_entry(Metadata('Made Up', ['Nobody']))\n"
            "rows = [{'type': 'highlight', 'uuid': u, 'highlighted_text': 'words ' + u,\n"
            "         'timestamp': '2026-01-01T00:00:00.000Z'} for u in ('gone', 'kept')]\n"
            "db.merge_annotations_for_book(book, 'EPUB', rows, user_type='local', user='viewer')\n"
            "db.merge_annotations_for_book(book, 'EPUB', rows[:1], user_type='web', user='other')\n"
        )
        subprocess.run([CALIBRE_DEBUG, "-e", str(script), "--", str(self.library)],
                       check=True, capture_output=True)

    def texts(self, path):
        with contextlib.closing(sqlite3.connect(path)) as conn:
            return sorted(filter(None, (json.loads(data).get("highlighted_text") for (data,) in
                                        conn.execute("SELECT annot_data FROM annotations"))))

    def test_deletes_every_copy_after_backing_up(self):
        self.queue("gone", "never-existed")
        status, said = self.run_tool(self.library / "metadata.db")
        self.assertEqual(status, 0, said)
        self.assertEqual(self.texts(self.library / "metadata.db"), ["words kept"])
        [copy] = self.backups.iterdir()
        self.assertEqual(self.texts(copy), ["words gone", "words gone", "words kept"])
        # Done: the next deploy has nothing to do.
        self.assertEqual(self.run_tool(self.library / "metadata.db")[1], "")
        self.assertEqual(len(list(self.backups.iterdir())), 1)
