"""Related highlights: passages from other books, by meaning or by unusual words in common."""
import os
import re
import sqlite3
import unittest
from contextlib import closing
from unittest import mock

from app import app, meaning, related
from app.freeform import add_highlight
from app.utils import toggle_archived, toggle_favorite
from tests.helpers import CapsuleTestCase, _annot_data, create_database, database_at


def ranked(highlights, annotation_id):
    """Ids related to `annotation_id` among (id, book, text) rows, best first."""
    return [other for other, _ in related.rank(related.build_index(highlights), annotation_id)]


class TestWords(unittest.TestCase):
    def test_case_and_accents_are_ignored_and_the_written_form_is_kept(self):
        self.assertEqual(related.words("Örkény LIGHTHOUSE"), {"orkeny": "örkény", "lighthouse": "lighthouse"})

    def test_short_words_numbers_and_contractions_are_left_out(self):
        self.assertEqual(set(related.words("an ox in 1929 wouldn't they're")), set())

    def test_possessive_counts_as_the_word_itself(self):
        self.assertEqual(set(related.words("old keeper’s keeper's")), {"old", "keeper"})

    def test_a_name_with_an_apostrophe_stays_whole(self):
        self.assertEqual(set(related.words("O'Brien")), {"o'brien"})

    def test_hungarian_function_words_are_left_out(self):
        self.assertEqual(set(related.words("Hogy nem csak világítótorony")), {"vilagitotorony"})

    def test_decomposed_accents_do_not_split_a_word(self):
        self.assertEqual(set(related.words("ba\u0301torsa\u0301g")), {"batorsag"})


class TestRank(unittest.TestCase):
    def test_passages_sharing_two_unusual_words_are_related(self):
        rows = [("a", 1, "lighthouse keeper"), ("b", 2, "a keeper of the lighthouse"), ("c", 3, "ropes and tar")]
        index = related.build_index(rows)
        self.assertEqual(related.rank(index, "a"), [("b", ["keeper", "lighthouse"])])

    def test_one_shared_word_is_not_enough(self):
        self.assertEqual(ranked([("a", 1, "lighthouse keeper"), ("b", 2, "lighthouse lamp")], "a"), [])

    def test_the_same_book_is_left_out(self):
        rows = [("a", 1, "lighthouse keeper"), ("b", 1, "lighthouse keeper again")]
        self.assertEqual(ranked(rows, "a"), [])

    def test_words_that_many_highlights_have_do_not_count(self):
        common = [(f"c{i}", 3, "harbour morning") for i in range(related.MIN_CAP)]
        rows = [("a", 1, "harbour morning tide"), ("b", 2, "harbour morning gulls"), *common]
        self.assertEqual(ranked(rows, "a"), [])

    def test_more_and_rarer_shared_words_rank_first(self):
        rows = [
            ("a", 1, "lighthouse keeper lantern"),
            ("two", 2, "lighthouse keeper stairs"),
            ("three", 3, "lighthouse keeper lantern"  " stairs"),
        ]
        self.assertEqual(ranked(rows, "a"), ["three", "two"])

    def test_a_copy_of_the_same_passage_is_left_out(self):
        rows = [("a", 1, "The lighthouse keeper."), ("b", 2, "the lighthouse keeper")]
        self.assertEqual(ranked(rows, "a"), [])

    def test_unknown_highlight_has_nothing_related(self):
        self.assertEqual(ranked([("a", 1, "lighthouse keeper")], "nope"), [])


# (id, book, text). The books are the fixture's 1 to 3, plus two more.
PASSAGES = [
    ("source", 1, "The lighthouse keeper trimmed the lantern wick."),
    ("same-book", 1, "Another lighthouse keeper, another lantern."),
    ("best", 2, "A lighthouse keeper polished the lantern before dusk."),
    ("second-of-book", 2, "The keeper of that lighthouse drank."),
    ("third", 3, "No lighthouse needs a keeper now."),
    ("fourth", 4, "Keeper and lighthouse: an old marriage of two trades, long past."),
    ("fifth", 5, "Who would be a keeper in a lighthouse today, when machines do all of it alone?"),
    ("unrelated", 3, "Ropes and tar."),
]


class TestMarking(unittest.TestCase):
    def test_marks_every_spelling_of_a_shared_word(self):
        text = "Keeper\u2019s log: the KEEPER, a lighthouse-keeper."
        parts = related.mark(text, ["keeper", "lighthouse"])
        self.assertEqual("".join(part for part, _ in parts), text)
        self.assertEqual(
            [(part, word) for part, word in parts if word],
            [("Keeper\u2019s", "keeper"), ("KEEPER", "keeper"), ("lighthouse", "lighthouse"), ("keeper", "keeper")],
        )

    def test_accents_do_not_matter(self):
        parts = related.mark("Ba\u0301torsa\u0301g!", ["batorsag"])
        self.assertEqual(parts, [("Bátorság", "batorsag"), ("!", None)])

    def test_a_word_keeps_its_colour_in_every_card(self):
        colors = related.color_words([["lantern", "keeper"], ["wick", "keeper"]], 7)
        self.assertEqual(sorted(colors), ["keeper", "lantern", "wick"])
        self.assertNotEqual(colors["lantern"], colors["keeper"])
        self.assertNotEqual(colors["wick"], colors["keeper"])

    def test_words_of_one_card_never_share_a_colour(self):
        cards = [list("abcdef"), list("ghijkl"), list("agmnop")]
        colors = related.color_words(cards, 7)
        for card in cards:
            self.assertEqual(len({colors[word] for word in card}), len(card), card)


class PassagesTestCase(CapsuleTestCase):
    """A library of PASSAGES, and ways to ask what is related. No tests of its own."""

    def setUp(self):
        super().setUp()
        # Seven of the passages say "lighthouse", which a library this small would call common.
        patcher = mock.patch.object(related, "MIN_CAP", 10)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.path = os.path.join(self._tmpdir.name, "related.db")
        if os.path.exists(self.path):
            os.remove(self.path)
        create_database(self.path, with_rows=False)
        with closing(sqlite3.connect(self.path)) as conn, conn:
            conn.executemany("INSERT INTO books (id, title) VALUES (?, ?)", [(4, "Book Four"), (5, "Book Five")])
        self.insert(PASSAGES)
        database = database_at(self.path)
        database.__enter__()
        self.addCleanup(database.__exit__, None, None, None)

    def insert(self, passages):
        with closing(sqlite3.connect(self.path)) as conn, conn:
            conn.executemany(
                "INSERT INTO annotations (annot_id, book, timestamp, annot_data) VALUES (?, ?, ?, ?)",
                [(annot_id, book, 1000.0, _annot_data(text)) for annot_id, book, text in passages],
            )

    def related_ids(self, url="/focused?annotation_id=source"):
        """The highlights the related section links to, in order."""
        response = self.client.get(url)
        self.assertEqual(response.status_code, 200)
        html = response.get_data(as_text=True)
        return re.findall(r'href="/focused\?[^"]*annotation_id=([^"&]+)[^"]*"[^>]*data-related', html)

    def mark(self, toggle, *annotation_ids):
        with app.app_context():
            for annotation_id in annotation_ids:
                toggle(annotation_id)


class TestRelatedOnFocusedView(PassagesTestCase):
    def test_shows_three_passages_at_most_one_per_book_best_first(self):
        found = self.related_ids()
        self.assertEqual(len(found), 3)
        self.assertEqual(found[0], "best")
        self.assertNotIn("same-book", found)
        self.assertNotIn("second-of-book", found)

    def test_shows_the_passage_its_book_and_the_shared_words(self):
        html = self.client.get("/focused?annotation_id=source").get_data(as_text=True)
        self.assertIn("Related highlights", html)
        plain = re.sub(r"<[^>]+>", "", html)
        self.assertIn("polished the lantern before dusk", plain)
        self.assertIn("Shares: lantern, keeper, lighthouse", plain)
        self.assertIn('href="/focused?book_id=2&amp;annotation_id=best&amp;stay=1"', html)

    def test_a_shared_word_has_one_style_in_the_text_and_the_list(self):
        html = self.client.get("/focused?annotation_id=source").get_data(as_text=True)
        styles = {}
        for style, written in re.findall(r'<span class="([^"]*)" data-shared>([^<]+)</span>', html):
            styles.setdefault(written.lower(), []).append(style)
        self.assertEqual(sorted(styles), ["keeper", "lantern", "lighthouse"])
        for word, found in styles.items():
            self.assertGreater(len(found), 1, word)
            self.assertEqual(len(set(found)), 1, word)
        self.assertEqual(len({found[0] for found in styles.values()}), 3)

    def styles_in(self, html):
        return {written.lower(): style for style, written
                in re.findall(r'<span class="([^"]*)" data-shared>([^<]+)</span>', html)}

    def test_the_highlight_in_focus_is_colored_like_the_cards(self):
        for url in ("/focused?annotation_id=source", "/focused?annotation_id=source&context=1"):
            html = self.client.get(url).get_data(as_text=True)
            own, cards = html.split("Related highlights")
            self.assertEqual(sorted(self.styles_in(own)), ["keeper", "lantern", "lighthouse"], url)
            self.assertEqual(self.styles_in(own), self.styles_in(cards), url)

    def test_coloring_leaves_the_text_to_share_as_it_was(self):
        html = self.client.get("/focused?annotation_id=source").get_data(as_text=True)
        shown = re.search(r"<p [^>]*data-highlight-text[^>]*>(.*?)</p>", html, re.S).group(1)
        self.assertEqual(re.sub(r"<[^>]+>", "", shown).strip(), dict((i, t) for i, _, t in PASSAGES)["source"])

    def test_colored_inside_the_book_text_but_not_around_the_highlight(self):
        excerpt = {"problem": None, "approximate": False, "has_before": False, "has_after": False,
                   "hide_url": "/focused", "more_url": None, "paragraphs": [
                       {"heading": False, "segments": [("A keeper before. ", False), ("The keeper slept.", True)]}]}
        with app.test_request_context():
            in_context = app.jinja_env.get_template("macros.html").module.in_context
            html = str(in_context({"text": "The keeper slept."}, excerpt, {"keeper": 0}))
        self.assertEqual(html.count("data-shared"), 1)
        self.assertLess(html.index("A keeper before. "), html.index("data-shared"))

    def test_marked_text_stays_escaped(self):
        self.insert([("markup", 4, "<b>lantern</b> keeper")])
        self.mark(toggle_archived, "best", "second-of-book", "third", "fourth", "fifth")
        html = self.client.get("/focused?annotation_id=source").get_data(as_text=True)
        self.assertNotIn("<b>", html)
        self.assertIn("&lt;b&gt;", html)

    def test_no_section_when_nothing_is_related(self):
        html = self.client.get("/focused?annotation_id=unrelated").get_data(as_text=True)
        self.assertNotIn("Related highlights", html)

    def test_shown_in_the_context_view_too(self):
        self.assertEqual(self.related_ids("/focused?annotation_id=source&context=1")[0], "best")

    def test_archived_passages_are_hidden(self):
        self.mark(toggle_archived, "best")
        found = self.related_ids()
        self.assertNotIn("best", found)
        self.assertEqual(found[0], "second-of-book")

    def test_favorites_only_narrows_the_suggestions(self):
        self.mark(toggle_favorite, "source", "third")
        self.client.post("/favorites_only", data={"on": "1"}, headers=self.csrf_headers())
        self.assertEqual(self.related_ids("/focused?annotation_id=source&stay=1"), ["third"])
        # Entering the view afresh turns it off.
        self.assertEqual(self.related_ids("/focused?annotation_id=source")[0], "best")

    def test_a_highlight_added_later_is_found(self):
        self.assertEqual(self.related_ids("/focused?annotation_id=unrelated"), [])
        with app.app_context():
            add_highlight(kind="other", title="Rigging", text="Tar on ropes, sailors say.", notes="")
        self.assertEqual(len(self.related_ids("/focused?annotation_id=unrelated")), 1)


class TestRelatedByMeaning(PassagesTestCase):
    def store(self, nearest, text=None):
        """Write what a deploy would have for "source": `nearest` as its closest, in order."""
        texts = {annotation_id: passage for annotation_id, _, passage in PASSAGES}
        ids = ["source", *nearest]
        rows = [(n, annotation_id, meaning.text_hash(texts.get(annotation_id, "gone")), b"")
                for n, annotation_id in enumerate(ids)]
        rows[0] = (0, "source", meaning.text_hash(text or texts["source"]),
                   meaning.pack(list(range(1, len(ids)))))
        path = app.config["RELATED_DB"]
        if os.path.exists(path):
            os.remove(path)
        with closing(sqlite3.connect(path)) as conn, conn:
            conn.executescript(meaning.SCHEMA)
            conn.executemany("INSERT INTO highlights VALUES (?, ?, ?, ?)", rows)

    def test_the_stored_order_is_shown_at_most_one_per_book(self):
        self.store(["unrelated", "second-of-book", "best", "fifth", "third"])

        self.assertEqual(self.related_ids(), ["unrelated", "second-of-book", "fifth"])

    def test_the_same_book_and_highlights_since_gone_are_left_out(self):
        self.store(["same-book", "gone", "fourth"])

        self.assertEqual(self.related_ids(), ["fourth"])

    def test_archived_and_favorites_only_apply(self):
        self.store(["unrelated", "fourth", "fifth"])
        self.mark(toggle_archived, "unrelated")
        self.assertEqual(self.related_ids(), ["fourth", "fifth"])

        self.mark(toggle_favorite, "source", "fifth")
        self.client.post("/favorites_only", data={"on": "1"}, headers=self.csrf_headers())
        self.assertEqual(self.related_ids("/focused?annotation_id=source&stay=1"), ["fifth"])

    def test_shared_words_are_still_coloured_where_there_are_any(self):
        self.store(["best", "unrelated"])

        plain = re.sub(r"<[^>]+>", "", self.client.get("/focused?annotation_id=source").get_data(as_text=True))

        # One card shares words and says which; the other has no such line.
        self.assertIn("Shares: lantern, keeper, lighthouse", plain)
        self.assertEqual(plain.count("Shares:"), 1)

    def test_shared_words_are_used_for_a_highlight_the_file_does_not_cover(self):
        self.store(["unrelated"])
        self.assertEqual(self.related_ids("/focused?annotation_id=best")[0], "same-book")

    def test_shared_words_are_used_once_the_text_has_changed(self):
        self.store(["unrelated"], text="What it said at the last deploy.")

        self.assertEqual(self.related_ids()[0], "best")


if __name__ == "__main__":
    unittest.main()
