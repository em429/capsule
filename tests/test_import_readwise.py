import csv
import os
import sqlite3
import tempfile
import unittest
from unittest import mock

from tools import import_readwise as rw

COLUMNS = ["Highlight", "Book Title", "Book Author", "Amazon Book ID", "Note", "Color",
           "Tags", "Location Type", "Location", "Highlighted at", "Document tags"]
ALREADY_THERE = "A passage that is long enough and already stored in the Calibre library."


class ImportTestCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.csv = os.path.join(self.tmp.name, "export.csv")
        rows = [
            ("New passage", "Dune: Deluxe Edition", "Frank Herbert", "", "a note", "favorite"),
            (ALREADY_THERE, "Dune: Deluxe Edition", "Frank Herbert", "", "", "favorite"),
            ("Thrown away", "Dune: Deluxe Edition", "Frank Herbert", "", "", "discard"),
            ("From paper", "Unknown Book", "Nobody", "", "", ""),
        ]
        with open(self.csv, "w", newline="") as f:
            writer = csv.DictWriter(f, COLUMNS)
            writer.writeheader()
            for i, (text, title, author, asin, note, tags) in enumerate(rows):
                writer.writerow({
                    "Highlight": text, "Book Title": title, "Book Author": author,
                    "Amazon Book ID": asin, "Note": note, "Tags": tags,
                    "Highlighted at": f"2024-01-0{i + 1} 10:00:00.000000+00:00",
                })
        with sqlite3.connect(os.path.join(self.tmp.name, "metadata.db")) as conn:
            conn.executescript("""
                CREATE TABLE books (id INTEGER PRIMARY KEY, title TEXT);
                CREATE TABLE authors (id INTEGER PRIMARY KEY, name TEXT);
                CREATE TABLE books_authors_link (book INTEGER, author INTEGER);
                CREATE TABLE identifiers (book INTEGER, type TEXT, val TEXT);
                CREATE TABLE data (book INTEGER, format TEXT);
                CREATE TABLE annotations (book INTEGER, user TEXT, annot_id TEXT, annot_type TEXT, annot_data TEXT);
                INSERT INTO books VALUES (1, 'Dune'), (2, 'Emma');
                INSERT INTO authors VALUES (1, 'Frank Herbert'), (2, 'Jane Austen');
                INSERT INTO books_authors_link VALUES (1, 1), (2, 2);
                INSERT INTO identifiers VALUES (2, 'mobi-asin', 'B000TEST00');
                INSERT INTO data VALUES (1, 'AZW3'), (1, 'EPUB');
            """)
            conn.execute(
                "INSERT INTO annotations VALUES (1, 'viewer', 'calibre-uuid', 'highlight', json_object('highlighted_text', ?))",
                (ALREADY_THERE,),
            )
        self.export = rw.read_export(self.csv)
        self.library = rw.read_library(self.tmp.name)

    def test_export_groups_by_title_and_drops_discarded(self):
        self.assertEqual([len(h) for h in self.export.values()], [2, 1])

    def test_popular_highlights_added_by_readwise_are_left_out(self):
        path = os.path.join(self.tmp.name, "popular.csv")
        rows = [  # (text, Amazon Book ID, Location Type, Tags, Note)
            ("Popular with others", "B000TEST00", "order", "", ""),
            ("First of a popular batch", "B000TEST00", "", "funny", ""),
            ("Popular, but I favorited it", "B000TEST00", "order", "favorite", ""),
            ("Popular, but I wrote on it", "B000TEST00", "order", "", "my note"),
            ("Mine, from a Kindle", "B000TEST00", "location", "", ""),
            ("Mine, from Reader", "", "offset", "", ""),
            ("Mine, ordered, no Amazon book", "", "order", "", ""),
        ]
        with open(path, "w", newline="") as f:
            writer = csv.DictWriter(f, COLUMNS)
            writer.writeheader()
            for text, asin, location_type, tags, note in rows:
                writer.writerow({"Highlight": text, "Book Title": "Dune", "Amazon Book ID": asin,
                                 "Location Type": location_type, "Tags": tags, "Note": note})
        with mock.patch("builtins.print") as printed:
            (highlights,) = rw.read_export(path).values()
        self.assertEqual([h["text"] for h in highlights], [row[0] for row in rows[2:]])
        self.assertIn("Left out 2 popular highlights", printed.call_args.args[0])

    def write_export(self, rows):
        path = os.path.join(self.tmp.name, "other.csv")
        with open(path, "w", newline="") as f:
            writer = csv.DictWriter(f, COLUMNS)
            writer.writeheader()
            for row in rows:
                writer.writerow(row)
        return path

    def test_prospero_and_trading_are_left_out(self):
        def row(text, title, author="", document_tags="", tags=""):
            return {"Highlight": text, "Book Title": title, "Book Author": author,
                    "Document tags": document_tags, "Tags": tags}

        path = self.write_export([
            row("a", "Signals", "Prospero_ai"),
            row("b", "Caveat Emptor", "George Kailas"),
            row("c", "Options as a strategic investment", "McMillan"),
            row("d", "Lessons", "Me", document_tags="finance,prospero"),
            row("e", "Market notes", document_tags="shortlist,trading", tags="favorite"),
            row("f", "Trading Lessons", "Me"),
            row("g", "Adoption and Other Stories"),
            row("h", "Nexus", "Harari", document_tags="history", tags="trading"),
        ])
        with mock.patch("builtins.print") as printed:
            export = rw.read_export(path)
        self.assertEqual([h["text"] for v in export.values() for h in v], ["g", "h"])
        self.assertIn("Left out 6 highlights", printed.call_args.args[0])

    def test_lindy_newsletter_is_filed_without_asking(self):
        path = self.write_export([
            {"Highlight": "one", "Book Title": "On Gambling", "Book Author": "The Lindy Newsletter"},
            {"Highlight": "two", "Book Title": "An Empire | The Lindy Newsletter", "Book Author": "x"},
        ])
        expected = {"to": "freeform", "kind": "other", "title": "Lindy Newsletter"}
        matches = os.path.join(self.tmp.name, "matches.json")
        with mock.patch("builtins.input") as asked, mock.patch("builtins.print"):
            rw.main(["match", "--library", self.tmp.name, "--csv", path, "--matches", matches])
        asked.assert_not_called()

        # An answer saved before the rule existed does not override it.
        saved = {rw.book_key("On Gambling", "The Lindy Newsletter"): {"to": "skip"}}
        plan = rw.build_plan(rw.read_export(path), self.library, {}, saved)
        self.assertEqual([(i["kind"], i["title"]) for i in plan["seed"]["freeform"]],
                         [(expected["kind"], expected["title"])] * 2)

    def test_kiszamolo_is_filed_automatically_with_or_without_accents(self):
        expected = {"to": "freeform", "kind": "other", "title": "Kiszamolo"}
        self.assertEqual(rw.automatic_answer("Zsugori vagy takar\u00e9kos?", "Kiszamolo"), expected)
        self.assertEqual(rw.automatic_answer("Kisz\u00e1mol\u00f3 Akad\u00e9mia 1", "Kisz\u00e1mol\u00f3"), expected)
        self.assertIsNone(rw.automatic_answer("Dune", "Frank Herbert"))

    def test_sites_and_authors_are_filed_automatically(self):
        cases = {
            ("Quoting Zach Holman", "Simon Willison's Weblog"): "Simon Willison",
            ("Claude Artifacts", "simonwillison.net"): "Simon Willison",
            ("Reader Twitter List: December 01, 2024 PM Edition", "Gromble"): "Twitter",
            ("Wisereads Vol. 62", "hello@readwise.io (Readwise)"): "Readwise",
            ("Reader Public Beta Update #9", "Daniel Doyon"): "Readwise",
            ("The premise trap", "David Heinemeier Hansson (dhh@hey.com)"): "DHH",
            ("Small Talk is Good", "Paul Skallas"): "Lindy Newsletter",
            ("Take the Leap - More To That", "Lawrence Yeo"): "More To That",
        }
        for (title, author), category in cases.items():
            self.assertEqual(rw.automatic_answer(title, author)["title"], category, title)

    def test_an_article_filed_under_a_category_keeps_its_title(self):
        path = self.write_export([
            {"Highlight": "filed", "Book Title": "On Gambling", "Book Author": "The Lindy Newsletter"},
            {"Highlight": "own", "Book Title": "Paper Book", "Book Author": "x"},
        ])
        saved = {rw.book_key("Paper Book", "x"): {"to": "freeform", "kind": "book", "title": "Paper Book"}}
        plan = rw.build_plan(rw.read_export(path), self.library, {}, saved)
        self.assertEqual({i["text"]: i["source"] for i in plan["seed"]["freeform"]},
                         {"filed": "On Gambling", "own": None})

    def test_candidates_match_subtitled_title_and_asin(self):
        score, book_id = rw.candidates("Dune: Deluxe Edition", "Frank Herbert", set(), self.library)[0]
        self.assertEqual(book_id, 1)
        self.assertGreaterEqual(score, rw.STRONG_SCORE)
        self.assertEqual(rw.candidates("Totally different", "", {"B000TEST00"}, self.library)[0], (1.0, 2))

    def test_plan_splits_sources_and_keeps_favorites(self):
        matches = {
            rw.book_key("Dune: Deluxe Edition", "Frank Herbert"): {"to": "calibre", "book_id": 1},
            rw.book_key("Unknown Book", "Nobody"): {"to": "freeform", "kind": "book", "title": "My Book"},
        }
        plan = rw.build_plan(self.export, self.library, rw._existing(self.tmp.name), matches)
        (book,) = plan["books"]
        self.assertEqual((book["book_id"], book["format"]), (1, "EPUB"))
        (annotation,) = book["annotations"]
        self.assertEqual((annotation["highlighted_text"], annotation["notes"]), ("New passage", "a note"))
        self.assertTrue(annotation["timestamp"].startswith("2024-01-01T10:00:00"))
        self.assertEqual([item["title"] for item in plan["seed"]["freeform"]], ["My Book"])
        # The duplicate isn't imported, but its favorite moves to the copy Calibre has.
        self.assertEqual(plan["seed"]["favorites"], sorted(["calibre-uuid", annotation["uuid"]]))
        self.assertEqual(plan["counts"]["duplicate"], 1)

    def plan_for(self, text, note="", favorite=False, user="viewer"):
        with sqlite3.connect(os.path.join(self.tmp.name, "metadata.db")) as conn:
            conn.execute("UPDATE annotations SET user = ?", (user,))
        export = {("Dune", "Frank Herbert"): [{
            "hash": "h", "text": text, "notes": note, "asin": "", "favorite": favorite,
            "moment": rw.datetime(2024, 1, 1, tzinfo=rw.timezone.utc),
        }]}
        matches = {rw.book_key("Dune", "Frank Herbert"): {"to": "calibre", "book_id": 1}}
        return rw.build_plan(export, self.library, rw._existing(self.tmp.name), matches)

    def test_near_duplicates_keep_the_calibre_copy(self):
        longer = f"Before it. {ALREADY_THERE} And after it."
        shifted = ALREADY_THERE[20:] + " Then it carries on for one more short sentence."
        typo = ALREADY_THERE.replace("enough", "enuogh")
        for text in (longer, shifted, typo, ALREADY_THERE[:50]):
            plan = self.plan_for(text, note="only in readwise", favorite=True)
            self.assertEqual((plan["books"], plan["counts"]["duplicate"]), ([], 1), text)
            self.assertEqual(plan["seed"]["favorites"], ["calibre-uuid"], text)
            self.assertEqual(plan["notes"], {"calibre-uuid": ("Dune", "only in readwise")}, text)

    def test_a_calibre_note_is_not_replaced(self):
        self.plan_for(ALREADY_THERE)  # sets the annotation user
        with sqlite3.connect(os.path.join(self.tmp.name, "metadata.db")) as conn:
            conn.execute("UPDATE annotations SET annot_data = json_set(annot_data, '$.notes', 'mine')")
        plan = self.plan_for(ALREADY_THERE, note="from readwise")
        self.assertEqual((plan["notes"], plan["counts"]["duplicate"]), ({}, 1))

    def test_a_blank_calibre_note_counts_as_none(self):
        self.plan_for(ALREADY_THERE)  # sets the annotation user
        for blank in ("\n", "."):
            with sqlite3.connect(os.path.join(self.tmp.name, "metadata.db")) as conn:
                conn.execute("UPDATE annotations SET annot_data = json_set(annot_data, '$.notes', ?)", (blank,))
            plan = self.plan_for(ALREADY_THERE, note="from readwise")
            self.assertEqual(plan["notes"], {"calibre-uuid": ("Dune", "from readwise")}, repr(blank))

    def test_different_and_short_highlights_are_imported(self):
        for text in ("Something else entirely, also long enough to be compared properly.", "library"):
            self.assertEqual(self.plan_for(text)["counts"]["calibre"], 1, text)

    def test_earlier_imports_are_not_treated_as_calibre_copies(self):
        self.assertEqual(self.plan_for(ALREADY_THERE, user="readwise")["counts"]["calibre"], 1)

    def test_match_saves_each_answer_and_can_resume(self):
        matches = os.path.join(self.tmp.name, "matches.json")
        args = ["match", "--library", self.tmp.name, "--csv", self.csv, "--matches", matches]
        with mock.patch("builtins.input", side_effect=["", "q"]), mock.patch("builtins.print"):
            rw.main(args)  # Enter accepts the strong suggestion, then quit
        self.assertEqual(list(rw._load_json(matches, {}).values()), [{"to": "calibre", "book_id": 1}])
        with mock.patch("builtins.input", side_effect=["o", "Ideas"]), mock.patch("builtins.print"):
            rw.main(args)
        self.assertEqual(rw._load_json(matches, {})[rw.book_key("Unknown Book", "Nobody")],
                         {"to": "freeform", "kind": "other", "title": "Ideas"})

    def test_apply_without_write_changes_nothing(self):
        matches = os.path.join(self.tmp.name, "matches.json")
        seed = os.path.join(self.tmp.name, "seed.json")
        rw._save_json(matches, {rw.book_key("Unknown Book", "Nobody"): {"to": "skip"}})
        with mock.patch("builtins.print"), mock.patch.object(rw, "write_to_calibre") as write:
            rw.main(["apply", "--library", self.tmp.name, "--csv", self.csv,
                     "--matches", matches, "--seed", seed])
        write.assert_not_called()
        self.assertFalse(os.path.exists(seed))


if __name__ == "__main__":
    unittest.main()
