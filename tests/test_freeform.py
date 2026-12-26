"""Freeform highlights."""
import unittest
import contextlib
import sqlite3

from app import app
from app.freeform import add_highlight, update_highlight
from app.models.books import get_recent_books
from app.models.lists import get_focus_sequence, get_freeform_annotations
from app.models.stats import get_review_stats
from app.utils import all_tags, load_state
from tests.helpers import CapsuleTestCase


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


class TestCollectionTitles(CapsuleTestCase):
    def titles(self):
        with app.app_context():
            return [book["book_title"] for book in get_freeform_annotations().values()]

    def test_capitals_do_not_make_another_collection_but_accents_do(self):
        with app.app_context():
            add_highlight("book", "Örkény", "One")
            add_highlight("book", "ÖRKÉNY", "Two")
            add_highlight("book", "Orkeny", "Three")
        self.assertEqual(sorted(self.titles()), ["Orkeny", "Örkény"])

    def test_editing_a_lone_highlight_can_respell_its_collection(self):
        with app.app_context():
            highlight = add_highlight("book", "örkény", "One")
            update_highlight(highlight, "book", "Örkény", "One")
        self.assertEqual(self.titles(), ["Örkény"])


if __name__ == "__main__":
    unittest.main()
