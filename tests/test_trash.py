"""Deleted freeform highlights go to the trash before they are gone for good."""
import contextlib
import re
import sqlite3
import time
from html import unescape

from app import app
from app.freeform import add_highlight
from app.models import get_freeform_annotations
from app.seed import apply_seed
from app.utils import load_state
from tests.test_app import CapsuleTestCase

DAY = 86400


class TrashTestCase(CapsuleTestCase):
    def make(self, text, title="Paper Book", kind="book"):
        with app.app_context():
            return add_highlight(kind, title, text)

    def post(self, url, token=None, **data):
        headers = self.csrf_headers()
        return self.client.post(url, data={"csrf_token": token or headers["X-CSRFToken"], **data})

    def trash(self, highlight_id, days_ago=0):
        response = self.post(f"/freeform/{highlight_id}/delete")
        if days_ago:
            with contextlib.closing(sqlite3.connect(self.freeform_path)) as conn, conn:
                conn.execute("UPDATE highlights SET deleted_at = ? WHERE id = ?",
                             (time.time() - days_ago * DAY, highlight_id))
        return response

    def stored_ids(self):
        with contextlib.closing(sqlite3.connect(self.freeform_path)) as conn:
            return {row[0] for row in conn.execute("SELECT id FROM highlights")}

    def page(self, url="/trash"):
        return unescape(self.client.get(url).get_data(as_text=True))

    def favorite(self, highlight_id):
        self.client.post(f"/toggle_favorite/{highlight_id}", headers=self.csrf_headers())


class TestMoveToTrash(TrashTestCase):
    def test_deleting_keeps_the_highlight_and_what_was_stored_about_it(self):
        gone = self.make("Zebra passage")
        self.favorite(gone)

        self.assertEqual(self.trash(gone).status_code, 302)

        self.assertIn(gone, self.stored_ids())
        with app.app_context():
            self.assertTrue(load_state()[gone]["favorite"])
            self.assertEqual(get_freeform_annotations(), {})
        self.assertIn("Zebra passage", self.page())
        self.assertIn("Paper Book", self.page())

    def test_a_trashed_highlight_is_nowhere_else(self):
        gone = self.make("Zebra passage", title="Only Trashed")
        self.favorite(gone)
        self.post(f"/tags/add/{gone}", tags="stripes")
        self.trash(gone)
        for url in ("/freeform", "/favorites", "/books", "/search?q=zebra", "/tag?name=stripes"):
            with self.subTest(url=url):
                page = self.page(url)
                self.assertNotIn("Zebra passage", page)
                self.assertNotIn("Only Trashed", page)
        self.assertEqual(self.client.get(f"/freeform/{gone}/edit").status_code, 404)
        self.assertEqual(self.client.get(f"/focused?annotation_id={gone}").status_code, 404)
        self.assertEqual(self.post(f"/freeform/{gone}/delete").status_code, 404)

    def test_restore_brings_it_back_as_it_was(self):
        gone = self.make("Zebra passage")
        self.favorite(gone)
        self.trash(gone)

        self.assertEqual(self.post(f"/trash/{gone}/restore").location, "/trash")

        self.assertIn("Zebra passage", self.page("/favorites"))
        self.assertNotIn("Zebra passage", self.page())

    def test_the_trash_is_in_the_more_menu(self):
        more = self.page().split('id="more-menu"')[1].split("</details>")[0]
        self.assertRegex(more, r'href="/trash"[^>]*aria-current="page"')

    def test_a_file_from_before_the_trash_still_loads_and_gains_the_column(self):
        with contextlib.closing(sqlite3.connect(self.freeform_path)) as conn, conn:
            conn.executescript("""
                DROP TABLE IF EXISTS highlights; DROP TABLE IF EXISTS collections;
                CREATE TABLE collections (id INTEGER PRIMARY KEY, kind TEXT NOT NULL,
                                          title TEXT NOT NULL, UNIQUE (kind, title));
                CREATE TABLE highlights (id TEXT PRIMARY KEY, collection_id INTEGER NOT NULL,
                                         text TEXT NOT NULL, notes TEXT, timestamp REAL NOT NULL,
                                         source TEXT);
                INSERT INTO collections VALUES (1, 'other', 'Essays');
                INSERT INTO highlights VALUES ('ff-old', 1, 'Old one', NULL, 1.0, NULL);
            """)
        self.assertIn("Old one", self.page("/freeform"))
        self.assertNotIn("Old one", self.page())
        self.trash("ff-old")
        self.assertIn("Old one", self.page())

    def test_seeding_again_leaves_a_trashed_highlight_in_the_trash(self):
        path = self.freeform_path + ".seed.json"
        with open(path, "w") as f:
            f.write('{"favorites": [], "freeform": [{"id": "ff-seed", "kind": "book",'
                    ' "title": "Seeded", "text": "Seeded text", "timestamp": 1.0}]}')
        with app.app_context():
            apply_seed(path)
        self.trash("ff-seed")
        with app.app_context():
            apply_seed(path)
            self.assertEqual(get_freeform_annotations(), {})

    def test_the_tag_counts_include_trashed_highlights(self):
        # Renaming or deleting a tag changes them too.
        gone = self.make("Zebra passage")
        self.post(f"/tags/add/{gone}", tags="stripes")
        self.trash(gone)
        self.assertIn("removed from 1 highlight.", self.page("/tag/delete?name=stripes"))


class TestPermanentDelete(TrashTestCase):
    def test_delete_removes_the_highlight_and_what_was_stored_about_it(self):
        gone, kept = self.make("Gone"), self.make("Kept")
        for highlight_id in (gone, kept):
            self.favorite(highlight_id)
            self.trash(highlight_id)

        self.assertEqual(self.post(f"/trash/{gone}/delete").location, "/trash")

        self.assertEqual(self.stored_ids(), {kept})
        with app.app_context():
            self.assertEqual(list(load_state()), [kept])

    def test_only_a_trashed_highlight_can_be_deleted_for_good(self):
        live = self.make("Live")
        self.assertEqual(self.post(f"/trash/{live}/delete").status_code, 404)
        self.assertEqual(self.post(f"/trash/{live}/restore").status_code, 404)
        self.assertEqual(self.post("/trash/ff-missing/delete").status_code, 404)
        self.assertIn(live, self.stored_ids())

    def test_posts_need_the_token_and_the_page_asks_first(self):
        gone = self.make("Gone")
        self.trash(gone)
        for url in (f"/trash/{gone}/delete", f"/trash/{gone}/restore", "/trash/delete_old"):
            with self.subTest(url=url):
                self.assertEqual(self.post(url, token="wrong", before="0").status_code, 403)
        self.assertEqual(self.client.get(f"/trash/{gone}/delete").status_code, 405)
        self.assertRegex(self.page(), rf'action="/trash/{gone}/delete"[^>]*data-confirm="[^"]+"')
        self.assertIn(gone, self.stored_ids())


class TestDeleteOld(TrashTestCase):
    def old_form(self):
        """(the confirmation asked, the cutoff sent) by the button on the trash page."""
        found = re.search(r'action="/trash/delete_old"[^>]*data-confirm="([^"]*)".*?name="before" value="([^"]+)"',
                          self.page(), re.S)
        return found.groups() if found else (None, None)

    def test_the_confirmation_counts_highlights_and_books(self):
        for text, title, days in (("a", "One", 31), ("b", "One", 45), ("c", "Two", 90), ("d", "Three", 5)):
            self.trash(self.make(text, title=title), days_ago=days)
        question, _ = self.old_form()
        self.assertIn("3 highlights", question)
        self.assertIn("across 2 books?", question)
        self.assertIn("Are you sure", question)

    def test_other_items_are_not_called_books(self):
        self.trash(self.make("a"), days_ago=31)
        self.trash(self.make("b", title="Recipes", kind="other"), days_ago=31)
        self.assertIn("across 1 book and 1 other item?", self.old_form()[0])

    def test_deletes_only_what_was_trashed_over_thirty_days_ago(self):
        old = self.make("old")
        recent = self.make("recent")
        live = self.make("live")
        self.favorite(old)
        self.trash(old, days_ago=31)
        self.trash(recent, days_ago=29)
        _, before = self.old_form()

        self.assertEqual(self.post("/trash/delete_old", before=before).location, "/trash")

        self.assertEqual(self.stored_ids(), {recent, live})
        with app.app_context():
            self.assertNotIn(old, load_state())

    def test_deletes_no_more_than_was_counted(self):
        self.trash(self.make("first"), days_ago=40)
        _, before = self.old_form()
        # Old enough by the time the button is pressed, but newer than what the page counted.
        later = self.make("later")
        self.trash(later)
        with contextlib.closing(sqlite3.connect(self.freeform_path)) as conn, conn:
            conn.execute("UPDATE highlights SET deleted_at = ? WHERE id = ?", (float(before) + 1, later))
        self.post("/trash/delete_old", before=before)
        self.assertEqual(self.stored_ids(), {later})

    def test_a_cutoff_in_the_future_still_spares_recent_ones(self):
        recent = self.make("recent")
        self.trash(recent, days_ago=2)
        self.post("/trash/delete_old", before=str(time.time() + DAY))
        self.assertIn(recent, self.stored_ids())
        for bad in ("", "nan", "soon"):
            self.assertEqual(self.post("/trash/delete_old", before=bad).status_code, 400)

    def test_the_button_is_disabled_with_nothing_old_enough(self):
        self.trash(self.make("recent"))
        self.assertIsNone(self.old_form()[0])
        self.assertRegex(self.page(), r"<button[^>]*disabled[^>]*>delete items trashed over 30 days ago")
