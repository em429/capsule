"""tools/pdf_to_epub.py: the EPUB's text, and highlights landing on the same words."""
import contextlib
import io
import json
import tempfile
import unittest
import zipfile
from pathlib import Path

from tools import pdf_to_epub as tool

try:
    import pymupdf
except ImportError:
    pymupdf = None

HASH = "0123456789abcdef0123456789abcdef"


def sample_pdf():
    """Two chapters on three pages, with a running header, page numbers and a hyphenated word."""
    doc = pymupdf.open()
    pages = [
        ["#Chapter 1", "The first line of the opening paragraph goes on here,", "and it ends with an extraordi-",
         "nary word. The same words again.", ">A second paragraph has the same words again and runs",
         "all the way down to the foot of this page, where it is"],
        ["cut in half by the page break.", ">Then a short one closes the chapter for good and all."],
        ["#Chapter 2", "Nothing much happens in the second chapter of the book."],
    ]
    for number, lines in enumerate(pages, 1):
        page = doc.new_page(width=400, height=600)
        page.insert_text((150, 30), "RUNNING HEADER", fontsize=8)
        page.insert_text((195, 580), str(number), fontsize=8)
        y = 80
        for line in lines:
            if line.startswith("#"):
                page.insert_text((50, y), line[1:], fontsize=20)
                y += 40
            else:
                page.insert_text((65 if line[0] == ">" else 50, y), line.lstrip(">"), fontsize=11, fontname="tiro")
                y += 14
    return doc.tobytes()


def note(id, page, text, node=0, offset=0, **more):
    cfi = f"epubcfi(/6/{2 * page}!/4/4/{2 * (node + 1)}/1,:{offset},:{offset + len(text)})"
    return {"id": id, "type": "annotation", "cfi": cfi, "text": text, "style": "highlight", "color": "green",
            "note": "", "createdAt": 1, "updatedAt": 2, **more}


class LibraryTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.books = self.root / "Readest" / "Books"
        (self.books / HASH).mkdir(parents=True)
        (self.books / HASH / "Örök könyv.pdf").write_bytes(b"%PDF")
        (self.books / HASH / "config.json").write_text(json.dumps({"booknotes": [{"id": "a"}]}))
        (self.books / "library.json").write_text(json.dumps([
            {"hash": HASH, "format": "PDF", "title": "Örök könyv"},
            {"hash": "other", "format": "PDF", "title": "Örök könyv 2"},
            {"hash": "epub", "format": "EPUB", "title": "An EPUB"},
            {"hash": "gone", "format": "PDF", "title": "Deleted", "deletedAt": 5},
        ]))

    def test_folder_and_backup_zip(self):
        backup = self.root / "backup.zip"
        with zipfile.ZipFile(backup, "w") as out:
            for path in self.books.rglob("*.*"):
                out.write(path, path.relative_to(self.books))
        for source in (self.root, self.books, backup):
            library = tool.Library(source)
            book = library.find_book("orok KONYV")
            self.assertEqual(book["hash"], HASH)
            self.assertEqual(library.pdf_bytes(book), b"%PDF")
            self.assertEqual(library.notes(book), ([{"id": "a"}], False))

    def test_unclear_or_missing_titles(self):
        library = tool.Library(self.root)
        for title, message in (("Örök", "More than one"), ("An EPUB", "No PDF"), ("Deleted", "No PDF")):
            with self.assertRaisesRegex(tool.ConversionError, message):
                library.find_book(title)
        with self.assertRaisesRegex(tool.ConversionError, "Download it"):
            library.pdf_bytes(library.find_book("Örök könyv 2"))


class AddressTest(unittest.TestCase):
    def test_page_and_node(self):
        self.assertEqual(tool.cfi_page("epubcfi(/6/10!/4/4/6/1,:3,:9)"), (4, (2, 3)))
        self.assertEqual(tool.cfi_page("epubcfi(/6/2!/4/4,/8/1:5,/12/1:2)"), (0, (3, 5)))
        self.assertEqual(tool.cfi_page("epubcfi(/6/2)"), (0, None))
        self.assertEqual(tool.cfi_page(""), (None, None))


@unittest.skipUnless(pymupdf, "needs requirements-pdf.txt")
class ConvertTest(unittest.TestCase):
    def convert(self, notes=()):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        epub, annotations, stats = tool.convert(sample_pdf(), folder.name, "A: book", "Someone", "en", notes)
        self.assertEqual(stats["wrong"], 0)
        self.assertEqual(epub.name, "A_ book.epub")
        book = zipfile.ZipFile(epub)
        self.addCleanup(book.close)
        entries = json.loads(annotations.read_text())["annotations"] if annotations else []
        return book, {e["id"]: e for e in entries}, stats

    def test_text_is_reflowed(self):
        book, _, stats = self.convert()
        self.assertEqual(book.infolist()[0].filename, "mimetype")
        self.assertEqual(book.infolist()[0].compress_type, zipfile.ZIP_STORED)
        self.assertEqual(stats["chapters"], 2)
        first = book.read("OEBPS/c001.xhtml").decode()
        self.assertIn(">Chapter 1</h1>", first)
        self.assertIn("an extraordinary word.", first)
        self.assertIn("where it is cut in half by the page break.</p>", first)
        self.assertEqual(first.count("<p"), 3)
        self.assertNotIn("RUNNING", first)
        self.assertIn("Nothing much", book.read("OEBPS/c002.xhtml").decode())
        self.assertIn(">Chapter 2</a>", book.read("OEBPS/nav.xhtml").decode())

    def test_highlights_land_on_their_words(self):
        book, entries, stats = self.convert([
            # As Readest saves one over a line break
            note("hyphen", 1, "ends with an extraordi-\nnary word", 3, 7, note="why?"),
            note("second page", 2, "half by the page", 1, 7),
            note("chapter 2", 3, "second chapter", 2, 28),
            note("bookmark", 3, "", type="bookmark"),
        ])
        self.assertEqual((stats["moved"], stats["lost"]), (4, []))
        self.assertEqual(tool.resolve(book, entries["hyphen"]["cfi"]), "ends with an extraordinary word")
        self.assertEqual(entries["hyphen"]["note"], "why?")
        self.assertEqual(entries["hyphen"]["color"], "green")
        self.assertEqual(tool.resolve(book, entries["second page"]["cfi"]), "half by the page")
        self.assertTrue(entries["chapter 2"]["cfi"].startswith("epubcfi(/6/4!"))
        self.assertTrue(entries["bookmark"]["cfi"].startswith("epubcfi(/6/4!"))

    def test_a_repeated_phrase_takes_the_nearest_place(self):
        # Two nodes a line: the text and its <br>. The header comes first, then the page number.
        _, entries, _ = self.convert([note("first", 1, "same words again", 10, 15),
                                      note("second", 1, "same words again", 12, 27)])
        self.assertIn("!/4/4,", entries["first"]["cfi"])
        self.assertIn("!/4/6,", entries["second"]["cfi"])

    def test_what_cannot_be_moved_is_counted(self):
        _, entries, stats = self.convert([
            note("elsewhere", 1, "words that are not in this book"), note("deleted", 1, "first line", deletedAt=9),
            note("ink", 1, "", type="ink"), note("no page", 40, "first line")])
        self.assertEqual(entries, {})
        self.assertEqual([i for _, i in stats["lost"]], ["elsewhere", "no page"])
        self.assertEqual((stats["total"], stats["unsupported"]), (2, 1))

    def test_text_past_the_page_edge(self):
        doc = pymupdf.open()
        page = doc.new_page(width=300, height=400)
        page.insert_text((50, 80), "This line of the page runs on past its right edge, to the very end.", fontsize=11)
        page.insert_text((50, 500), "Below the page altogether.", fontsize=11)
        with tempfile.TemporaryDirectory() as folder:
            epub, _, _ = tool.convert(doc.tobytes(), folder, "Wide")
            with zipfile.ZipFile(epub) as book:
                text = book.read("OEBPS/c001.xhtml").decode()
        self.assertIn("to the very end.", text)
        self.assertNotIn("Below the page", text)

    def test_a_scan_is_refused(self):
        doc = pymupdf.open()
        doc.new_page()
        with tempfile.TemporaryDirectory() as folder:
            pdf = Path(folder) / "scan.pdf"
            doc.save(pdf)
            with contextlib.redirect_stderr(io.StringIO()) as err:
                self.assertEqual(tool.main([str(pdf), "-o", folder]), 1)
        self.assertIn("OCR", err.getvalue())


if __name__ == "__main__":
    unittest.main()
