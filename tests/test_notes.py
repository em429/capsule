"""Notes added or edited in Capsule. They're kept in FREEFORM_DB; Calibre is never written."""
import json
import re
import sqlite3
from contextlib import closing
from html import unescape

from app import app
from app.freeform import add_highlight
from tests.test_app import BOOK_TWO, BOOK_THREE, NOTE_ID, THIRD_BOOK_ID, CapsuleTestCase

WARNING = "data-note-overlap"


class TestNotes(CapsuleTestCase):
    def setUp(self):
        super().setUp()
        self.addCleanup(self.set_calibre_note, NOTE_ID, "A note")
        self.addCleanup(self.set_calibre_note, THIRD_BOOK_ID, None)

    def set_calibre_note(self, annot_id, note):
        """What editing the note in Calibre, then deploying, does."""
        with closing(sqlite3.connect(self.db_path)) as conn, conn:
            conn.execute(
                "UPDATE annotations SET annot_data = json_set(annot_data, '$.notes', ?) WHERE annot_id = ?",
                (note, annot_id),
            )

    def calibre_note(self, annot_id):
        with closing(sqlite3.connect(self.db_path)) as conn:
            data = conn.execute("SELECT annot_data FROM annotations WHERE annot_id = ?", (annot_id,)).fetchone()
        return json.loads(data[0])["notes"]

    def save(self, annot_id, note, **kwargs):
        return self.client.post(f"/note/{annot_id}", data={"note": note}, headers=self.csrf_headers(), **kwargs)

    def page(self, url):
        return unescape(self.client.get(url).get_data(as_text=True))

    def shown_notes(self, url):
        """(the note on the card, the Capsule note behind the warning) for the first of each."""
        html = self.page(url)
        found = [re.search(rf"<p[^>]*\b{name}\b[^>]*>(.*?)</p>", html, re.S)
                 for name in ("data-note-text", "data-capsule-note")]
        return tuple(match and match.group(1) for match in found)

    def test_add_a_note(self):
        response = self.save(THIRD_BOOK_ID, "  Added here\r\nsecond line  ")
        self.assertEqual(response.status_code, 200)
        self.assertIn("Added here\nsecond line", unescape(response.get_json()["html"]))
        self.assertEqual(self.shown_notes(f"/book/{BOOK_THREE}"), ("Added here\nsecond line", None))
        self.assertIsNone(self.calibre_note(THIRD_BOOK_ID))

    def test_edit_a_calibre_note(self):
        self.save(NOTE_ID, "Rewritten")
        self.assertEqual(self.shown_notes(f"/focused?annotation_id={NOTE_ID}"), ("Rewritten", None))
        self.assertEqual(self.calibre_note(NOTE_ID), "A note")

    def test_an_emptied_note_is_gone(self):
        self.save(NOTE_ID, "")
        self.assertEqual(self.shown_notes(f"/focused?annotation_id={NOTE_ID}"), (None, None))
        self.assertNotIn("Highlight with a note", self.page("/highlights_with_notes"))

    def test_the_notes_page_and_search_use_the_saved_text(self):
        self.set_calibre_note(THIRD_BOOK_ID, "Quokka")
        self.save(THIRD_BOOK_ID, "Zebra thought")
        self.assertIn("Zebra thought", self.page("/highlights_with_notes"))
        self.assertIn("Third book highlight", self.get_unmarked("/search?q=zebra").get_data(as_text=True))
        self.assertNotIn("Third book highlight", self.page("/search?q=quokka"))

    def test_a_calibre_note_added_later_wins_with_a_warning(self):
        self.save(THIRD_BOOK_ID, "From Capsule")
        self.set_calibre_note(THIRD_BOOK_ID, "From Calibre")
        url = f"/focused?annotation_id={THIRD_BOOK_ID}"
        self.assertEqual(self.shown_notes(url), ("From Calibre", "From Capsule"))
        self.assertIn(WARNING, self.page(url))
        self.assertIn("show Capsule note", self.page(url))

    def test_a_calibre_note_changed_later_wins_with_a_warning(self):
        self.save(NOTE_ID, "From Capsule")
        self.set_calibre_note(NOTE_ID, "Changed in Calibre")
        self.assertEqual(self.shown_notes(f"/focused?annotation_id={NOTE_ID}"),
                         ("Changed in Calibre", "From Capsule"))

    def test_search_finds_the_hidden_capsule_note_and_opens_it(self):
        self.save(THIRD_BOOK_ID, "Zebra thought")
        self.set_calibre_note(THIRD_BOOK_ID, "From Calibre")
        html = self.client.get("/search?q=zebra").get_data(as_text=True)
        self.assertRegex(html, r"<details data-note-overlap[^>]*\bopen\b")

    def test_no_warning_without_two_different_notes(self):
        url = f"/focused?annotation_id={NOTE_ID}"
        for capsule, calibre, shown in (
            ("Same", "Same", "Same"),           # typed into Calibre too
            ("Kept", "", "Kept"),               # deleted in Calibre: Capsule's is the only one
            ("", "New in Calibre", "New in Calibre"),
        ):
            with self.subTest(capsule=capsule, calibre=calibre):
                self.set_calibre_note(NOTE_ID, "A note")
                self.save(NOTE_ID, capsule)
                self.set_calibre_note(NOTE_ID, calibre)
                self.assertEqual(self.shown_notes(url), (shown, None))
                self.assertNotIn(WARNING, self.page(url))

    def test_saving_over_an_overlap_ends_it(self):
        self.save(THIRD_BOOK_ID, "From Capsule")
        self.set_calibre_note(THIRD_BOOK_ID, "From Calibre")
        url = f"/focused?annotation_id={THIRD_BOOK_ID}"
        # The editor starts with both, so saving loses neither.
        self.assertIn('data-note="From Calibre\n\nFrom Capsule"', self.page(url))
        self.save(THIRD_BOOK_ID, "Merged")
        self.assertEqual(self.shown_notes(url), ("Merged", None))

    def test_menu_offers_add_or_edit(self):
        for url, label in ((f"/focused?annotation_id={THIRD_BOOK_ID}", "add note"),
                           (f"/focused?annotation_id={NOTE_ID}", "edit note")):
            with self.subTest(label=label):
                html = self.page(url)
                menu = html[html.index("<details data-menu class"):]
                menu = menu[:menu.index("</details>")]
                self.assertIn(f"<span data-label>{label}</span>", menu)

    def test_freeform_note_is_stored_on_the_highlight(self):
        with app.app_context():
            annot_id = add_highlight("other", "Sayings", "Freeform passage")
        self.save(annot_id, "Mine")
        self.assertIn("Mine", self.page(f"/freeform/{annot_id}/edit"))
        self.assertEqual(self.shown_notes("/freeform"), ("Mine", None))

    def test_bad_requests(self):
        self.assertEqual(self.save("no-such-highlight", "x").status_code, 404)
        self.assertEqual(self.save("4", "x").status_code, 404)
        self.assertEqual(self.save(NOTE_ID, "x" * 20001).status_code, 400)
        self.assertEqual(self.client.post(f"/note/{NOTE_ID}", data={"note": "x"}).status_code, 403)
        self.assertEqual(self.client.post(f"/note/{NOTE_ID}", headers=self.csrf_headers()).status_code, 400)
        self.assertEqual(self.shown_notes(f"/book/{BOOK_TWO}"), ("A note", None))
