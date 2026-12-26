# PDF to EPUB, with Readest highlights

`tools/pdf_to_epub.py` turns a PDF into a reflowable EPUB and moves the highlights made on it in [Readest](https://readest.com). It runs on its own, apart from the app, on the machine with the Readest library:

```bash
venv/bin/python3 -m pip install -r requirements-pdf.txt
venv/bin/python3 -m tools.pdf_to_epub --title "Some book" -o ~/Desktop
```

`--library` takes Readest's data folder, or a backup zip made in Readest, if the library isn't in its usual place. A PDF file works too: `book.pdf --annotations book-annotations.json`, with the annotations exported from Readest as JSON.

It writes an EPUB and, if there is anything to move, an annotations file. Open the EPUB in Readest, then choose **Import Annotations** and the Readest file. The library itself is only read.

- Highlights are found again by their text, so colors, styles and notes come along; a bookmark goes to the start of its page's text. Pages with a highlight that wasn't found, whose text matched only approximately, or whose place is a guess (a short word that is on the page many times), are listed at the end.
- Running headers and page numbers are left out. Charts drawn with lines, table layout, links and handwriting are not carried over.
- A scanned PDF needs OCR first.

## Related

- [Overview](overview.md)
