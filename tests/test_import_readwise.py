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
                CREATE TABLE annotations (book INTEGER, annot_id TEXT, annot_type TEXT, annot_data TEXT);
                INSERT INTO books VALUES (1, 'Dune'), (2, 'Emma');
                INSERT INTO authors VALUES (1, 'Frank Herbert'), (2, 'Jane Austen');
                INSERT INTO books_authors_link VALUES (1, 1), (2, 2);
                INSERT INTO identifiers VALUES (2, 'mobi-asin', 'B000TEST00');
                INSERT INTO data VALUES (1, 'AZW3'), (1, 'EPUB');
            """)
            conn.execute(
                "INSERT INTO annotations VALUES (1, 'calibre-uuid', 'highlight', json_object('highlighted_text', ?))",
                (ALREADY_THERE,),
            )
        self.export = rw.read_export(self.csv)
        self.library = rw.read_library(self.tmp.name)

    def test_export_groups_by_title_and_drops_discarded(self):
        self.assertEqual([len(h) for h in self.export.values()], [2, 1])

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
