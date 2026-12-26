---
name: pdf-to-epub
description: Convert a PDF to a reflowable EPUB and carry over the highlights made on it in Readest. Use when asked to convert a PDF (from the Readest library, a backup zip or a file) to EPUB, or to move Readest highlights from a PDF to an EPUB.
---

`tools/pdf_to_epub.py` does the work. [PDF to EPUB](../../../documentation/product/description/pdf-to-epub.md) describes what carries over. All paths below are relative to the repo root. It runs on the machine that has the files and only reads the Readest library.

## Setup

```bash
venv/bin/python3 -m pip install -r requirements-pdf.txt
```

Use `venv/bin/python3 -m pip`, not `venv/bin/pip`: the two can belong to different Python versions, and then the package isn't found. On an Intel Mac, don't upgrade PyMuPDF past the pin; newer versions try to compile and fail.

## Convert

From the Readest library on this machine:

```bash
venv/bin/python3 -m tools.pdf_to_epub --title "<title>" -o ~/Desktop
```

`--library <backup.zip>` reads a Readest backup instead.

**"No highlights to move"** although the person has highlights: this machine's Readest hasn't synced them (the book's folder has no `config.json`). Either they open the book in Readest here, signed in, and you run it again, or they export **Export Annotations > JSON (Readest)** and you pass that file, with the PDF from the library folder:

```bash
venv/bin/python3 -m tools.pdf_to_epub <book.pdf> --title "<title>" --annotations <annotations.json> -o ~/Desktop
```

## Check the result

- Every highlight should be moved. Exit code 2 means some weren't (their pages are listed), or an address failed the tool's own check (only a count is printed).
- "Text differed a little": compare the old and new `text` of those entries (match them by `id`) without printing the passages. A page number that the selection included is expected. Missing words are a bug in the tool: find them in the PDF, fix it and add a test to `tests/test_pdf_to_epub.py`.
- Ask the person to add the EPUB to Readest, choose **Import Annotations**, pick the new `-annotations.json` (not the one they exported) and look at a few highlights. After a rerun, they remove the earlier EPUB from Readest first.

The repo is public: titles, text and findings from the person's books stay out of code, tests and commit messages.
