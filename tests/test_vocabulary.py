"""The "vocabulary" tag: looked up, but never resurfaced or counted with the rest."""
import unittest

from app.freeform import add_highlight
from app.models.books import get_book_annotations
from app.models.digest import get_digest_annotations, get_or_create_digest
from app.models.lists import get_favorited_annotations, get_highlights_with_notes, search_annotations
from app.models.reviewing import get_due_annotations, get_flashback_annotations, get_random_annotations, pick_review_ids
from app.models.similar import get_related_annotations
from app.models.stats import get_reading_history, get_review_stats
from app import app
from app.utils import add_tags, digest_today, load_state, read_tags, toggle_archived, toggle_favorite, update_last_read
from tests.helpers import BOOK_TWO, CapsuleTestCase, FAVORITE_ID, FLASHBACK_IDS, NOTE_ID, THIRD_BOOK_ID

ALL_IDS = {*FLASHBACK_IDS, NOTE_ID, FAVORITE_ID, THIRD_BOOK_ID}
REST = ALL_IDS - {NOTE_ID}


def ids(annotations):
    return {annotation["id"] for annotation in annotations}


class VocabularyCase(CapsuleTestCase):
    def setUp(self):
        super().setUp()
        context = app.app_context()
        context.push()
        self.addCleanup(context.pop)

    def tag(self, *annotation_ids, name="Vocabulary"):
        for annotation_id in annotation_ids:
            add_tags(annotation_id, [name])


class TestLeftOut(VocabularyCase):
    def test_random_picks(self):
        self.tag(*REST)
        self.assertEqual(ids(get_random_annotations()), {NOTE_ID})
        self.assertEqual(get_random_annotations(favorite_filter=True), [])

    def test_due_and_review_sessions(self):
        self.tag(NOTE_ID)
        total, annotations = get_due_annotations()
        self.assertEqual((total, ids(annotations)), (len(REST), REST))
        self.assertEqual(set(pick_review_ids(None, None, 20)), REST)

    def test_digest(self):
        self.tag(*REST)
        self.assertEqual(get_or_create_digest(digest_today()), [NOTE_ID])

    def test_stored_digest_replaces_a_pick_tagged_since(self):
        day = digest_today()
        first = get_or_create_digest(day)
        self.tag(first[0])
        self.assertNotIn(first[0], get_or_create_digest(day))
        self.assertEqual(len(get_or_create_digest(day)), 3)

    def test_past_digest_drops_it(self):
        first = get_or_create_digest("2020-01-01")
        self.tag(first[0])
        self.assertNotIn(first[0], ids(get_digest_annotations("2020-01-01", create=False)))

    def test_flashback(self):
        self.tag(*FLASHBACK_IDS)
        self.assertEqual(get_flashback_annotations()["books"], [])

    def test_related_highlights(self):
        source = add_highlight("other", "Essays", "zyzzyva quokka")
        other = add_highlight("other", "Letters", "zyzzyva quokka again")
        self.assertEqual(ids(get_related_annotations(source)), {other})
        self.tag(other)
        self.assertEqual(get_related_annotations(source), [])

    def test_focused_view_of_all_books(self):
        self.tag(*REST)
        page = self.client.get("/focused").data
        self.assertIn(b"Highlight with a note", page)
        self.assertIn(b"1 / 1", page)

    def test_focused_view_still_shows_one_asked_for(self):
        self.tag(NOTE_ID)
        page = self.client.get(f"/focused?annotation_id={NOTE_ID}").data
        self.assertIn(b"Highlight with a note", page)


class TestKept(VocabularyCase):
    def test_book_pages_search_notes_and_favorites(self):
        self.tag(NOTE_ID)
        toggle_favorite(NOTE_ID)
        self.assertIn(NOTE_ID, ids(get_book_annotations(BOOK_TWO)["annotations"]))
        self.assertIn(NOTE_ID, ids(search_annotations("with a note")))
        self.assertIn(NOTE_ID, ids(get_highlights_with_notes()[BOOK_TWO]["annotations"]))
        self.assertIn(NOTE_ID, ids(get_favorited_annotations()[BOOK_TWO]["annotations"]))

    def test_focused_view_of_its_book(self):
        self.tag(NOTE_ID)
        page = self.client.get(f"/focused?book_id={BOOK_TWO}").data
        self.assertIn(b"/ 2", page)

    def test_tag_page_and_archived_page(self):
        self.tag(NOTE_ID)
        self.assertIn(b"Highlight with a note", self.client.get("/tag?name=vocabulary").data)
        toggle_archived(NOTE_ID)
        self.assertIn(b"Highlight with a note", self.client.get("/archived").data)


class TestStats(VocabularyCase):
    def test_counted_apart(self):
        toggle_favorite(NOTE_ID)
        update_last_read(NOTE_ID)
        self.tag(NOTE_ID)
        stats = get_review_stats()
        self.assertEqual(stats["vocabulary"], 1)
        self.assertEqual(stats["total"], len(REST))
        self.assertEqual((stats["read"], stats["favorites"], stats["marks"]), (0, 0, 0))
        self.assertEqual(get_reading_history()["today"], 0)

    def test_archived_vocabulary_is_in_neither_count(self):
        self.tag(NOTE_ID)
        toggle_archived(NOTE_ID)
        stats = get_review_stats()
        self.assertEqual((stats["vocabulary"], stats["archived"]), (0, 0))

    def test_page_links_to_the_words(self):
        self.tag(NOTE_ID)
        self.assertIn(b"/tag?name=vocabulary", self.client.get("/stats").data)


class TestVocabularyCollection(VocabularyCase):
    """Anything saved into the Vocabulary collection, as from the share sheet, is tagged."""

    def save(self, url, title, text="sonorous"):
        return self.client.post(
            url, data={"kind": "other", "title": title, "text": text}, headers=self.csrf_headers()
        )

    def tags_by_text(self, text):
        found = search_annotations(text)
        return read_tags(load_state(), found[0]["id"])

    def test_added(self):
        self.save("/freeform", "vocabulary")
        self.assertEqual(self.tags_by_text("sonorous"), ["vocabulary"])

    def test_moved_in(self):
        highlight_id = add_highlight("other", "Essays", "sonorous")
        self.save(f"/freeform/{highlight_id}/edit", "Vocabulary")
        self.assertEqual(self.tags_by_text("sonorous"), ["vocabulary"])

    def test_other_collections_are_not_tagged(self):
        self.save("/freeform", "Essays")
        self.assertEqual(self.tags_by_text("sonorous"), [])


if __name__ == "__main__":
    unittest.main()
