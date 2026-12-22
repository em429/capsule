import unittest

from app import app
from app.utils import load_state
from tests.test_app import (
    BOOK_ONE, BOOK_TWO, EMPTY_TEXT_ID, FAVORITE_ID, NOTE_ID, THIRD_BOOK_ID, CapsuleTestCase,
)


class TagTestCase(CapsuleTestCase):
    def add(self, annotation_id, tags):
        return self.client.post(
            f"/tags/add/{annotation_id}", data={"tags": tags}, headers=self.csrf_headers()
        )

    def remove(self, annotation_id, tag):
        return self.client.post(
            f"/tags/remove/{annotation_id}", data={"tag": tag}, headers=self.csrf_headers()
        )

    def stored(self, annotation_id):
        with app.app_context():
            return load_state().get(annotation_id, {}).get("tags", [])

    def page(self, name):
        return self.client.get("/tag", query_string={"name": name}).get_data(as_text=True)


class TestTagging(TagTestCase):
    def test_add_stores_tags_and_returns_the_new_tag_row(self):
        response = self.add(NOTE_ID, "  deep   work , focus,")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(self.stored(NOTE_ID), ["deep work", "focus"])
        self.assertIn("deep work", response.get_json()["html"])

    def test_same_tag_in_another_case_or_accent_keeps_the_first_spelling(self):
        self.add(NOTE_ID, "Halál")
        self.add(FAVORITE_ID, "halal")
        self.add(NOTE_ID, "HALAL")
        self.assertEqual(self.stored(NOTE_ID), ["Halál"])
        self.assertEqual(self.stored(FAVORITE_ID), ["Halál"])

    def test_remove_takes_one_tag_off_whatever_its_case(self):
        self.add(NOTE_ID, "focus, time")
        self.assertEqual(self.remove(NOTE_ID, "FOCUS").status_code, 200)
        self.assertEqual(self.stored(NOTE_ID), ["time"])

    def test_empty_or_overlong_tags_are_refused(self):
        self.assertEqual(self.add(NOTE_ID, " , ").status_code, 400)
        self.assertEqual(self.add(NOTE_ID, "x" * 51).status_code, 400)
        self.assertEqual(self.stored(NOTE_ID), [])

    def test_posts_need_the_csrf_token_and_refuse_row_ids(self):
        self.assertEqual(self.client.post(f"/tags/add/{NOTE_ID}", data={"tags": "a"}).status_code, 403)
        self.assertEqual(self.add("4", "a").status_code, 404)

    def test_cards_show_their_tags_and_link_to_the_tag_page(self):
        self.add(NOTE_ID, "deep work")
        for url in (f"/book/{BOOK_TWO}", f"/focused?annotation_id={NOTE_ID}", "/search?q=note",
                    "/highlights_with_notes"):
            with self.subTest(url=url):
                self.assertIn("/tag?name=deep+work", self.client.get(url).get_data(as_text=True))

    def test_adding_offers_the_tags_already_in_use(self):
        self.add(NOTE_ID, "focus")
        self.assertIn('<option value="focus">', self.client.get(f"/book/{BOOK_ONE}").get_data(as_text=True))


class TestWholeTag(TagTestCase):
    def post(self, url, **data):
        return self.client.post(url, data={**data, "csrf_token": self.csrf_headers()["X-CSRFToken"]})

    def test_rename_fixes_the_spelling_on_every_highlight(self):
        self.add(NOTE_ID, "fathres, other")
        self.add(THIRD_BOOK_ID, "fathres")
        response = self.post("/tag/rename", name="fathres", new_name="  fathers ")
        self.assertEqual(response.status_code, 302)
        self.assertIn("/tag?name=fathers", response.headers["Location"])
        self.assertEqual(self.stored(NOTE_ID), ["fathers", "other"])
        self.assertEqual(self.stored(THIRD_BOOK_ID), ["fathers"])

    def test_rename_can_change_only_case_and_accents(self):
        self.add(NOTE_ID, "halal")
        self.assertEqual(self.post("/tag/rename", name="halal", new_name="Halál").status_code, 302)
        self.assertEqual(self.stored(NOTE_ID), ["Halál"])

    def test_rename_onto_another_tag_asks_before_merging(self):
        self.add(NOTE_ID, "Time, tme")
        self.add(THIRD_BOOK_ID, "tme")
        response = self.post("/tag/rename", name="tme", new_name="time")
        self.assertEqual(response.status_code, 200)
        self.assertIn("merges", response.get_data(as_text=True))
        self.assertEqual(self.stored(THIRD_BOOK_ID), ["tme"])

        response = self.post("/tag/rename", name="tme", new_name="time", merge="1")
        self.assertEqual(response.status_code, 302)
        self.assertEqual(self.stored(NOTE_ID), ["Time"])  # once, as it was spelled
        self.assertEqual(self.stored(THIRD_BOOK_ID), ["Time"])

    def test_rename_refuses_bad_names_and_unknown_tags(self):
        self.add(NOTE_ID, "focus")
        for new_name in ("", "a, b", "x" * 51):
            with self.subTest(new_name=new_name):
                self.assertEqual(self.post("/tag/rename", name="focus", new_name=new_name).status_code, 400)
        self.assertEqual(self.post("/tag/rename", name="nothing", new_name="a").status_code, 404)
        self.assertEqual(self.client.post("/tag/rename", data={"name": "focus", "new_name": "a"}).status_code, 403)
        self.assertEqual(self.stored(NOTE_ID), ["focus"])

    def test_delete_first_says_how_many_highlights_lose_the_tag(self):
        self.add(NOTE_ID, "theme, kept")
        self.add(THIRD_BOOK_ID, "theme")
        self.add(EMPTY_TEXT_ID, "theme")  # no longer in the library, so not counted
        self.client.post(f"/toggle_archived/{THIRD_BOOK_ID}", headers=self.csrf_headers())
        page = " ".join(self.client.get("/tag/delete?name=Theme").get_data(as_text=True).split())
        self.assertIn("removed from 2 highlights (1 of them archived)", page)
        self.assertEqual(self.stored(NOTE_ID), ["theme", "kept"])

        response = self.post("/tag/delete", name="theme")
        self.assertEqual(response.status_code, 302)
        self.assertEqual(self.stored(NOTE_ID), ["kept"])
        for annotation_id in (THIRD_BOOK_ID, EMPTY_TEXT_ID):
            self.assertEqual(self.stored(annotation_id), [])

    def test_deleting_an_unknown_tag_is_not_found(self):
        self.assertEqual(self.client.get("/tag/delete?name=nothing").status_code, 404)
        self.assertEqual(self.post("/tag/delete", name="nothing").status_code, 404)

    def test_tag_page_offers_rename_and_delete_only_for_a_tag_in_use(self):
        self.add(NOTE_ID, "theme")
        self.assertIn('action="/tag/rename"', self.page("theme"))
        self.assertIn("/tag/delete?name=theme", self.page("theme"))
        self.assertNotIn("/tag/rename", self.page("nothing"))

    def test_favorites_only_narrows_the_tag_page(self):
        self.add(NOTE_ID, "theme")
        self.add(FAVORITE_ID, "theme")
        self.client.post(f"/toggle_favorite/{FAVORITE_ID}", headers=self.csrf_headers())
        self.client.post("/favorites_only", data={"on": "1"}, headers=self.csrf_headers())
        page = self.page("theme")
        self.assertIn("Favorited highlight", page)
        self.assertNotIn("Highlight with a note", page)
        self.assertIn('id="favorites-notice"', page)


class TestTagPages(TagTestCase):
    def test_empty_index_says_where_to_add_a_tag(self):
        page = self.client.get("/tags").get_data(as_text=True)
        self.assertIn("Open the ⋯ menu on a highlight and choose “edit tags” to add one.", page)

    def test_every_card_has_a_done_button_beside_its_tags(self):
        self.assertIn("done-tags-btn", self.client.get(f"/book/{BOOK_TWO}").get_data(as_text=True))
        self.assertIn("done-tags-btn", self.add(NOTE_ID, "focus").get_json()["html"])

    def test_tag_page_groups_passages_from_several_books(self):
        self.add(NOTE_ID, "theme")
        self.add(THIRD_BOOK_ID, "theme")
        page = self.page("Theme")
        self.assertIn("Highlight with a note", page)
        self.assertIn("Third book highlight", page)
        self.assertIn("Book Two", page)
        self.assertIn("Book Three", page)
        self.assertNotIn("Favorited highlight", page)
        self.assertIn("2 highlights across 2 books", " ".join(page.split()))

    def test_tag_page_includes_freeform_highlights(self):
        self.client.post("/freeform", data={
            "kind": "book", "title": "Paper Book", "text": "Typed from paper",
            "csrf_token": self.csrf_headers()["X-CSRFToken"],
        })
        with app.app_context():
            from app.models import get_freeform_annotations
            (collection,) = get_freeform_annotations().values()
        self.add(collection["annotations"][0]["id"], "theme")
        self.assertIn("Typed from paper", self.page("theme"))

    def test_index_counts_each_tag_and_is_in_the_navigation(self):
        self.add(NOTE_ID, "beta, Alpha")
        self.add(THIRD_BOOK_ID, "beta")
        page = " ".join(self.client.get("/tags").get_data(as_text=True).split())
        self.assertLess(page.index('data-tag="Alpha"'), page.index('data-tag="beta"'))
        self.assertRegex(page, r'data-tag="beta".*?>2<')
        self.assertIn('href="/tags" class=', page)

    def test_archived_and_removed_highlights_are_left_out(self):
        self.add(NOTE_ID, "theme")
        self.add(EMPTY_TEXT_ID, "ghost")
        self.client.post(f"/toggle_archived/{NOTE_ID}", headers=self.csrf_headers())
        self.assertNotIn("Highlight with a note", self.page("theme"))
        index = self.client.get("/tags").get_data(as_text=True)
        self.assertNotIn('data-tag="theme"', index)
        self.assertNotIn('data-tag="ghost"', index)

    def test_unknown_tag_shows_an_empty_page(self):
        response = self.client.get("/tag?name=nothing")
        self.assertEqual(response.status_code, 200)
        self.assertIn("No highlights with this tag", response.get_data(as_text=True))


if __name__ == "__main__":
    unittest.main()
