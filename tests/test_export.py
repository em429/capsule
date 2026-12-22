"""Exporting highlights as Markdown or JSON."""
import json
import unittest

from app.freeform import add_highlight, trash_highlight
from app.utils import add_tags, toggle_archived, toggle_favorite, update_last_read
from app import app
from tests.helpers import BOOK_ONE, BOOK_TWO, FAVORITE_ID, NOTE_ID, CapsuleTestCase, _uid


class TestExport(CapsuleTestCase):
    def export(self, **args):
        return self.client.get("/export", query_string=args)

    def books(self, **args):
        response = self.export(format="json", **args)
        self.assertEqual(response.status_code, 200)
        return {book["title"]: book for book in json.loads(response.data)["books"]}

    def highlights(self, **args):
        return {h["id"]: h for book in self.books(**args).values() for h in book["highlights"]}

    def test_json_holds_every_highlight_with_what_is_known_about_it(self):
        with app.test_request_context():
            toggle_favorite(FAVORITE_ID)
            add_tags(FAVORITE_ID, ["sea", "light"])
            update_last_read(FAVORITE_ID)
        books = self.books()
        self.assertEqual(list(books), ["Book One", "Book Three", "Book Two"])
        self.assertEqual(books["Book Two"]["authors"], "Örkény Example & Sample, Jr.")
        highlights = self.highlights()
        self.assertEqual(sorted(highlights), [_uid(n) for n in range(1, 7)])
        favorite = highlights[FAVORITE_ID]
        self.assertEqual(favorite["text"], "Favorited highlight")
        self.assertEqual(favorite["chapter"], "Chapter")
        self.assertEqual(favorite["tags"], ["sea", "light"])
        self.assertTrue(favorite["favorite"])
        self.assertFalse(favorite["archived"])
        self.assertEqual(favorite["read_count"], 1)
        self.assertRegex(favorite["highlighted_at"], r"^\d{4}-\d\d-\d\dT")
        self.assertRegex(favorite["last_read"], r"^\d{4}-\d\d-\d\dT")
        self.assertIsNone(highlights[NOTE_ID]["last_read"])
        self.assertEqual(highlights[NOTE_ID]["note"], "A note")

    def test_archived_are_included_and_marked(self):
        with app.test_request_context():
            toggle_archived(NOTE_ID)
        self.assertTrue(self.highlights()[NOTE_ID]["archived"])

    def test_favorites_only_does_not_narrow_it(self):
        with self.client.session_transaction() as session:
            session["favorites_only"] = True
        self.assertEqual(len(self.highlights()), 6)

    def test_one_book(self):
        self.assertEqual(list(self.books(book_id=BOOK_TWO)), ["Book Two"])

    def test_one_tag(self):
        with app.test_request_context():
            add_tags(NOTE_ID, ["Örök"])
            add_tags(_uid(1), ["Örök"])
            toggle_archived(_uid(1))
        self.assertEqual(sorted(self.highlights(tag="orok")), [_uid(1), NOTE_ID])

    def test_freeform_collections_are_included_and_the_trash_is_not(self):
        with app.app_context():
            kept = add_highlight("book", "Paper Book", "From paper", "")
            gone = add_highlight("book", "Paper Book", "Thrown away", "")
            trash_highlight(gone)
        highlights = self.highlights()
        self.assertEqual(highlights[kept]["text"], "From paper")
        self.assertNotIn(gone, highlights)

    def test_markdown(self):
        with app.app_context():
            add_highlight("book", "Paper Book", "First line\n\nThird line", "my\nnote")
        with app.test_request_context():
            toggle_favorite(NOTE_ID)
            add_tags(NOTE_ID, ["sea"])
        text = self.export(format="md").get_data(as_text=True)
        self.assertIn("## Book Two\n\n*Örkény Example & Sample, Jr.*\n", text)
        self.assertIn("> Highlight with a note\n\n**Note:** A note\n\n", text)
        self.assertRegex(text, r"\d{4}-\d\d-\d\d · Chapter · favorite · tags: sea\n")
        self.assertIn("> First line\n>\n> Third line\n\n**Note:** my\nnote\n", text)

    def test_downloads_under_a_name_that_says_what_it_is(self):
        day = r"\d{4}-\d\d-\d\d"
        for args, name in (({"format": "md"}, rf"capsule-{day}\.md"),
                           ({"format": "json", "book_id": BOOK_ONE}, rf"capsule-book-one-{day}\.json")):
            response = self.export(**args)
            self.assertRegex(response.headers["Content-Disposition"], rf"^attachment; filename={name}$")

    def test_bad_requests(self):
        self.assertEqual(self.export(format="pdf").status_code, 400)
        self.assertEqual(self.export(format="md", book_id=999).status_code, 404)
        self.assertEqual(self.export(format="md", tag="nothing").status_code, 404)

    def test_needs_a_login(self):
        self.assertEqual(app.test_client().get("/export?format=md").status_code, 401)

    def test_pages_offer_it(self):
        with app.test_request_context():
            add_tags(NOTE_ID, ["sea"])
        book = self.client.get(f"/book/{BOOK_ONE}").get_data(as_text=True)
        self.assertIn(f"/export?format=md&amp;book_id={BOOK_ONE}", book)
        self.assertIn(f"/export?format=json&amp;book_id={BOOK_ONE}", book)
        tag = self.client.get("/tag?name=sea").get_data(as_text=True)
        self.assertIn("/export?format=md&amp;tag=sea", tag)
        settings = self.client.get("/settings").get_data(as_text=True)
        self.assertIn('href="/export?format=md"', settings)
        self.assertIn('href="/export?format=json"', settings)


if __name__ == "__main__":
    unittest.main()
