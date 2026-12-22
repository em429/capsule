"""A card's menu: sharing and opening in Calibre."""
import unittest
import contextlib
import json
import re
import sqlite3
from html import unescape

from app import app
from app.freeform import add_highlight
from tests.helpers import BOOK_THREE, BOOK_TWO, CapsuleTestCase, NOTE_ID


def menu_data(html):
    """The data each card's "⋯" menu is filled from, one dict per card, in page order."""
    return [
        {name: unescape(value) for name, value in re.findall(r'data-([a-z-]+)="([^"]*)"', tag)}
        for tag in re.findall(r"<details data-menu data-card-menu[^>]*>", html)
    ]


class TestShareButton(CapsuleTestCase):
    """What script.js draws a highlight's share image from: the card's text and its menu."""

    def page(self, url):
        return self.client.get(url).get_data(as_text=True)

    def shared(self, url):
        keys = {"share-text": "text", "title": "title", "author": "author"}
        return [{keys[k]: v for k, v in menu.items() if k in keys} for menu in menu_data(self.page(url))]

    def passages(self, url):
        found = re.findall(r"<p[^>]*data-highlight-text[^>]*>(.*?)</p>", self.page(url), re.S)
        return [unescape(text).strip() for text in found]

    def test_menu_names_the_book_and_authors_and_the_card_holds_the_text(self):
        url = f"/book/{BOOK_TWO}"
        book = {"title": "Book Two", "author": "Örkény Example & Sample, Jr."}
        self.assertEqual(self.shared(url), [book, book])
        self.assertEqual(self.passages(url), ["Highlight with a note", "Favorited highlight"])

    def test_book_without_an_author(self):
        self.assertEqual(self.shared(f"/book/{BOOK_THREE}"), [{"title": "Book Three", "author": ""}])

    def test_context_view_menu_carries_the_passage_itself(self):
        self.assertEqual(
            self.shared(f"/focused?annotation_id={NOTE_ID}&context=1"),
            [{"text": "Highlight with a note", "title": "Book Two", "author": "Örkény Example & Sample, Jr."}],
        )

    def test_freeform_highlight_uses_its_collection_title(self):
        with app.app_context():
            add_highlight("other", 'A "quoted" <title>', 'Line one\nline "two" <b>')
        self.assertEqual(self.shared("/freeform"), [{"title": 'A "quoted" <title>', "author": ""}])
        self.assertEqual(self.passages("/freeform"), ['Line one\nline "two" <b>'])

    def test_every_page_with_cards_has_the_dialog(self):
        for url in ("/", f"/book/{BOOK_TWO}", "/focused", "/digest/today"):
            with self.subTest(url=url):
                self.assertIn('id="share-dialog"', self.page(url))


class TestCardMenu(CapsuleTestCase):
    """Favorite and "mark as read" stay on the card; the other actions are behind "⋯".
    The menu is on the page once, and script.js copies it into a card that is opened."""

    def page(self, url):
        return self.client.get(url).get_data(as_text=True)

    def template(self, url):
        html = self.page(url)
        start = html.index('<template id="card-menu-template">')
        return html[start:html.index("</template>", start)]

    def test_actions_are_on_the_page_once_however_many_cards(self):
        url = f"/book/{BOOK_TWO}"
        self.assertEqual(len(menu_data(self.page(url))), 2)
        for action in ("note-btn", "edit-tags-btn", "copy-btn", "share-btn", "archive-btn", "delete-btn",
                       "data-calibre-link", "data-edit-link"):
            with self.subTest(action=action):
                self.assertEqual(len(re.findall(rf'<[^>]*[" ]{action}[" >]', self.page(url))), 1)
                self.assertIn(action, self.template(url))
        for present in ("favorite-btn", "last-read-btn"):
            self.assertNotIn(present, self.template(url))

    def test_each_card_says_what_its_menu_acts_on(self):
        menu = menu_data(self.page(f"/book/{BOOK_TWO}"))[0]
        self.assertEqual(menu["annotation-id"], NOTE_ID)
        self.assertEqual(menu["archived"], "false")
        self.assertIn("calibre://", menu["calibre-url"])
        self.assertNotIn("edit-url", menu)

    def test_freeform_highlight_can_be_edited_and_not_opened_in_calibre(self):
        with app.app_context():
            annot_id = add_highlight("other", "Sayings", "Freeform passage")
        menu = menu_data(self.page("/freeform"))[0]
        self.assertEqual(menu["edit-url"], f"/freeform/{annot_id}/edit")
        self.assertNotIn("calibre-url", menu)

    def test_archived_highlight_says_so(self):
        self.client.post(f"/toggle_archived/{NOTE_ID}", headers=self.csrf_headers())
        self.assertEqual(menu_data(self.page("/archived"))[0]["archived"], "true")

    def test_each_icon_is_drawn_once_and_referred_to(self):
        html = self.page(f"/book/{BOOK_TWO}")
        card = html[html.index("transition-all duration-300 highlight"):]
        card = card[:card.index("</details>")]
        self.assertNotIn("<path", card)
        symbols = re.findall(r'<symbol id="([^"]+)"', html)
        self.assertEqual(len(symbols), len(set(symbols)))
        self.assertLessEqual(set(re.findall(r'<use href="#([^"]+)"', html)), set(symbols))

    def test_share_preview_offers_a_light_and_a_dark_theme(self):
        html = self.client.get("/").get_data(as_text=True)
        self.assertEqual(re.findall(r'name="share-theme" value="(\w+)"', html), ["light", "dark"])


class TestCalibreLink(CapsuleTestCase):
    def change_highlight(self, format, start_cfi=None):
        """Give the highlight with a note another format or position, for one test."""
        with contextlib.closing(sqlite3.connect(self.db_path)) as conn, conn:
            before = conn.execute(
                "SELECT format, annot_data FROM annotations WHERE annot_id = ?", (NOTE_ID,)).fetchone()
            data = json.loads(before[1])
            if start_cfi:
                data["start_cfi"] = start_cfi
            conn.execute("UPDATE annotations SET format = ?, annot_data = ? WHERE annot_id = ?",
                         (format, json.dumps(data), NOTE_ID))

        def restore():
            with contextlib.closing(sqlite3.connect(self.db_path)) as conn, conn:
                conn.execute("UPDATE annotations SET format = ?, annot_data = ? WHERE annot_id = ?",
                             (*before, NOTE_ID))

        self.addCleanup(restore)

    def links(self, url):
        page = self.client.get(url, follow_redirects=True).get_data(as_text=True)
        return [link for link in re.findall(r'data-calibre-url="(calibre://[^"]*)"', page)
                if "[mine]" in link]

    def test_link_asks_for_the_format_the_highlight_was_made_in(self):
        self.change_highlight("AZW3", start_cfi="/2/4[mine]/1:0")
        toggle_urls = [f"/toggle_favorite/{NOTE_ID}", f"/update_last_read/{NOTE_ID}"]
        self.client.post(toggle_urls[0], headers=self.csrf_headers())
        with self.client.session_transaction() as sess:
            sess.pop("favorites_only", None)
        pages = [f"/book/{BOOK_TWO}", f"/focused?annotation_id={NOTE_ID}",
                 f"/focused?annotation_id={NOTE_ID}&context=1", "/highlights_with_notes",
                 "/search?q=note", "/favorites", "/due", f"/review?ids={NOTE_ID}"]

        def check(url):
            links = self.links(url)
            self.assertTrue(links, url)
            for link in links:
                self.assertIn(f"/{BOOK_TWO}/AZW3?open_at=", link, url)

        for url in pages:
            check(url)
        self.client.post(f"/tags/add/{NOTE_ID}", data={"tags": "kept"}, headers=self.csrf_headers())
        check("/tag?name=kept")
        self.client.post(f"/toggle_archived/{NOTE_ID}", headers=self.csrf_headers())
        check("/archived")

    def test_the_library_is_the_folder_named_in_the_settings(self):
        # As Calibre names a library in its links: the folder, with "_" for spaces, and
        # in hex when it holds anything else that an address can't.
        self.change_highlight("EPUB", start_cfi="/2/4[mine]/1:0")
        for folder, library in ((None, "books"), ("My Books", "My_Books"),
                                ("Könyvek", "_hex_-4bc3b66e7976656b")):
            with self.subTest(folder=folder):
                if folder:
                    response = self.client.post(
                        "/settings", data={"calibre_folder": f" {folder} ", "csrf_token": "test-csrf-token"},
                        headers=self.csrf_headers())
                    self.assertEqual(response.status_code, 302)
                links = self.links(f"/book/{BOOK_TWO}")
                self.assertTrue(links)
                self.assertTrue(links[0].startswith(f"calibre://view-book/{library}/{BOOK_TWO}/EPUB?"), links[0])

    def test_a_path_or_an_empty_name_is_not_a_library_folder(self):
        for bad in ("", "  ", "a/b", "a\\b", "x" * 101):
            response = self.client.post(
                "/settings", data={"calibre_folder": bad}, headers=self.csrf_headers())
            self.assertEqual(response.status_code, 400, repr(bad))

    def test_position_from_the_book_file_cannot_break_out_of_the_link(self):
        self.change_highlight("EPUB", start_cfi='/2/4[a"onclick="x]/1:0')
        page = self.client.get(f"/book/{BOOK_TWO}").get_data(as_text=True)
        self.assertNotIn('"onclick="', page)
        self.assertIn("&#34;onclick=&#34;", page)


if __name__ == "__main__":
    unittest.main()
