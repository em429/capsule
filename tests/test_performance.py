"""Paged lists, the in-memory indexes and long-cached static files."""
import os
import re
import unittest
from unittest import mock

from app import app
from app.models import db, indexes, similar
from app.freeform import add_highlight
from app.utils import add_tags, fold_text, toggle_archived, toggle_favorite
from tests.helpers import (
    BOOK_ONE, BOOK_THREE, BOOK_TWO, FAVORITE_ID, FLASHBACK_IDS, NOTE_ID, THIRD_BOOK_ID,
    CapsuleTestCase, _uid,
)


@mock.patch("app.listing.PAGE_SIZE", 2)
class TestPagedLists(CapsuleTestCase):
    def page(self, url):
        response = self.client.get(url)
        self.assertEqual(response.status_code, 200, url)
        return response.get_data(as_text=True)

    def shown(self, page):
        """Ids of the highlights whose cards are on the page, in order."""
        return re.findall(r'data-card-menu data-annotation-id="([^"]+)"', page)

    def assert_paged(self, url, total):
        """Two to a page, each highlight once, and nothing lost."""
        joiner = "&" if "?" in url else "?"
        pages = -(-total // 2)
        ids = []
        for number in range(1, pages + 1):
            page = self.page(f"{url}{joiner}page={number}")
            self.assertIn(f"Page {number} of {pages}", page)
            ids += self.shown(page)
        self.assertEqual(len(ids), total)
        self.assertEqual(len(set(ids)), total)
        return ids

    def test_book_page(self):
        ids = self.assert_paged(f"/book/{BOOK_ONE}", 3)
        # Oldest first, as on one page.
        self.assertEqual(ids, list(reversed(FLASHBACK_IDS)))

    def test_book_page_by_position_keeps_the_sort_and_repeats_the_heading(self):
        second = self.page(f"/book/{BOOK_ONE}?sort=position&page=2")
        self.assertIn("data-chapter-heading", second)
        self.assertIn(f'href="/book/{BOOK_ONE}?sort=position&amp;page=1"', second)

    def test_favorites_summary_counts_every_page(self):
        with app.app_context():
            for annotation_id in (*FLASHBACK_IDS, FAVORITE_ID):
                toggle_favorite(annotation_id)
        self.assert_paged("/favorites", 4)
        for number in (1, 2):
            page = " ".join(self.page(f"/favorites?page={number}").split())
            self.assertIn("4 highlights favorited across 2 books", page)

    def test_archived(self):
        with app.app_context():
            for annotation_id in (*FLASHBACK_IDS, NOTE_ID):
                toggle_archived(annotation_id)
        self.assert_paged("/archived", 4)

    def test_notes(self):
        for number in range(3):
            add_note = {"kind": "book", "title": "Paper", "text": f"Passage {number}", "notes": "n"}
            with app.app_context():
                add_highlight(**add_note)
        self.assert_paged("/highlights_with_notes", 4)

    def test_tag_page_counts_every_page_and_keeps_the_name(self):
        with app.app_context():
            for annotation_id in (*FLASHBACK_IDS, NOTE_ID):
                add_tags(annotation_id, ["theme"])
        self.assert_paged("/tag?name=theme", 4)
        second = " ".join(self.page("/tag?name=theme&page=2").split())
        self.assertIn("4 highlights across 2 books", second)
        self.assertIn('href="/tag?name=theme&amp;page=1"', second)

    def test_page_links_keep_the_filters_which_apply_first(self):
        first = self.page(f"/book/{BOOK_ONE}?read=unread")
        self.assertIn(f'href="/book/{BOOK_ONE}?read=unread&amp;page=2"', first)
        self.assertNotIn('rel="next"', self.page(f"/book/{BOOK_ONE}?read=read"))

    def test_a_short_list_has_no_page_links(self):
        self.assertNotIn("Page 1 of", self.page(f"/book/{BOOK_THREE}"))

    def test_stray_address_arguments_do_not_break_the_links(self):
        self.page(f"/book/{BOOK_ONE}?book_id=2&_method=PUT&_external=1&endpoint=x")


class TestIndexes(CapsuleTestCase):
    def test_search_folds_each_highlight_once_until_the_data_changes(self):
        with app.app_context():
            add_highlight(kind="book", title="Paper", text="Örkény wrote this", notes="")
        self.client.get("/search?q=orkeny")
        with mock.patch("app.models.db.fold_text", wraps=fold_text) as folding:
            page = self.client.get("/search?q=orkeny")
        self.assertIn(b"wrote this", page.data)
        folded = [call.args[0] for call in folding.call_args_list]
        self.assertNotIn("Örkény wrote this", folded)

    def test_search_sees_a_change_at_once(self):
        self.client.get("/search?q=anything")
        with app.app_context():
            add_highlight(kind="book", title="Paper", text="Brand new Ünïque words", notes="")
        self.assertIn(b"Brand new", self.client.get("/search?q=unique").data)

    def test_prepared_indexes_are_not_built_again_by_a_request(self):
        with app.app_context():
            indexes.build_indexes()
        with mock.patch("app.related.build_index") as related_build:
            self.client.get(f"/focused?annotation_id={THIRD_BOOK_ID}")
            with app.app_context():
                indexes.build_indexes()
        related_build.assert_not_called()

    def test_indexes_are_built_again_after_a_change(self):
        with app.app_context():
            indexes.build_indexes()
            new_id = add_highlight(kind="book", title="Paper", text="Later passage", notes="")
            indexes.build_indexes()
            self.assertIn(new_id, similar.related_cache.get().book_of)
            self.assertIn("Later passage", db.folded_cache.get())


class TestStaticCaching(CapsuleTestCase):
    def script_url(self):
        page = self.client.get("/").get_data(as_text=True)
        return re.search(r'<script src="([^"]+)"', page).group(1)

    def cache_header(self, url):
        response = self.client.get(url)
        self.assertEqual(response.status_code, 200, url)
        response.close()
        return response.headers["Cache-Control"]

    def test_pages_link_versioned_files_which_are_cached_for_a_year(self):
        url = self.script_url()
        self.assertRegex(url, r"^/static/js/script\.js\?v=[0-9a-f]+$")
        header = self.cache_header(url)
        self.assertIn("max-age=31536000", header)
        self.assertIn("immutable", header)

    def test_without_the_current_version_a_file_is_checked_every_time(self):
        for url in ("/static/js/script.js", "/static/js/script.js?v=0000"):
            self.assertNotIn("max-age=31536000", self.cache_header(url), url)

    def test_the_version_follows_the_contents(self):
        path = os.path.join(app.static_folder, "test-version.txt")
        self.addCleanup(os.remove, path)
        urls = []
        for text in ("one", "three"):
            with open(path, "w") as f:
                f.write(text)
            with app.test_request_context():
                urls.append(app.jinja_env.globals["url_for"]("static", filename="test-version.txt"))
        self.assertNotEqual(*urls)

    def test_a_missing_file_has_no_version(self):
        with app.test_request_context():
            url = app.jinja_env.globals["url_for"]("static", filename="nothing.css")
        self.assertEqual(url, "/static/nothing.css")


if __name__ == "__main__":
    unittest.main()
