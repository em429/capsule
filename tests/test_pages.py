"""The main pages and the buttons on a card."""
import unittest
import json
import os
import re

from app import app
from app.models.reviewing import get_due_annotations
from app.models.stats import get_review_stats
from app.utils import is_favorite, toggle_favorite
from tests.helpers import (
    BOOK_TWO,
    CapsuleTestCase,
    FAVORITE_ID,
    NOTE_ID,
    create_database,
    database_at,
    shown_date,
)


class TestRoutes(CapsuleTestCase):
    def search(self, **params):
        return self.get_unmarked("/search", query_string=params).get_data(as_text=True)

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


if __name__ == "__main__":
    unittest.main()
