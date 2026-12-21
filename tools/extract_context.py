"""Store the text of every highlighted book, so Capsule can show highlights in context.

    python3 -m tools.extract_context --library ~/"Calibre Library"

Reads the library (never writes to it) and writes data/context.db. EPUB files are
read directly; other formats are converted with Calibre's ebook-convert first.
Books whose file hasn't changed since the last run are skipped, and a run that
changes nothing leaves the output file byte for byte as it was, so deploy.sh
only uploads it when there is something new. Prints counts and book ids, never text.
"""
import argparse
import codecs
import os
import posixpath
import re
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import zipfile
from contextlib import closing
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import unquote
from xml.etree import ElementTree

from app import context

DIRECT = ("EPUB", "KEPUB")
MAC_CONVERTER = "/Applications/calibre.app/Contents/MacOS/ebook-convert"

VOID = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "source", "track", "wbr"}
SKIP = {"head", "script", "style"}
HEADINGS = {"h1", "h2", "h3", "h4", "h5", "h6"}
BLOCKS = HEADINGS | {
    "address", "article", "aside", "blockquote", "body", "caption", "dd", "div", "dl", "dt", "figcaption",
    "figure", "footer", "header", "hr", "li", "main", "nav", "ol", "p", "pre", "section", "table", "tbody",
    "td", "th", "thead", "tr", "ul",
}


class _BlockParser(HTMLParser):
    """Split a document into paragraphs, each with the CFI path of its element."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.blocks = []
        # One entry per open element: [tag, cfi path, number of element children so far]
        self.stack = [["", "", 0]]
        self.parts = []
        self.path = ""
        self.heading = False
        self.skipping = 0

    def _flush(self):
        lines = (re.sub(r"\s+", " ", line).strip() for line in "".join(self.parts).split("\0"))
        text = "\n".join(line for line in lines if line)
        if text:
            self.blocks.append([self.path, int(self.heading), text])
        self.parts = []

    def _child(self):
        parent = self.stack[-1]
        parent[2] += 1
        return f"{parent[1]}/{parent[2] * 2}"

    def handle_starttag(self, tag, attrs):
        tag = tag.split(":")[-1]
        path = self._child()
        if tag in BLOCKS:
            self._flush()
        if tag == "br":
            self.parts.append("\0")
        if tag in VOID:
            return
        self.stack.append([tag, path, 0])
        if tag in SKIP:
            self.skipping += 1

    def handle_startendtag(self, tag, attrs):
        tag = tag.split(":")[-1]
        self._child()
        if tag in BLOCKS:
            self._flush()
        if tag == "br":
            self.parts.append("\0")

    def handle_endtag(self, tag):
        tag = tag.split(":")[-1]
        for depth in range(len(self.stack) - 1, 0, -1):
            if self.stack[depth][0] == tag:
                break
        else:
            return  # a stray end tag
        if tag in BLOCKS:
            self._flush()
        self.skipping -= sum(1 for entry in self.stack[depth:] if entry[0] in SKIP)
        del self.stack[depth:]

    def handle_data(self, data):
        if self.skipping:
            return
        if not self.parts or not "".join(self.parts).strip():
            # The paragraph starts here: it belongs to the nearest enclosing block.
            block = next((e for e in reversed(self.stack) if e[0] in BLOCKS), self.stack[-1])
            self.path = block[1]
            self.heading = block[0] in HEADINGS
        self.parts.append(data)


def parse_blocks(markup):
    parser = _BlockParser()
    parser.feed(markup)
    parser.close()
    parser._flush()
    return parser.blocks


def _decode(data):
    for bom, encoding in ((codecs.BOM_UTF8, "utf-8-sig"), (codecs.BOM_UTF16_LE, "utf-16"),
                          (codecs.BOM_UTF16_BE, "utf-16")):
        if data.startswith(bom):
            return data.decode(encoding, "replace")
    declared = re.search(rb"""encoding=["']([\w.-]+)["']""", data[:200])
    try:
        return data.decode(declared.group(1).decode() if declared else "utf-8", "replace")
    except LookupError:
        return data.decode("utf-8", "replace")


def epub_sections(path):
    """[(spine_index, blocks)] for an EPUB. The index is the position in the spine."""
    def local(element):
        return element.tag.rsplit("}", 1)[-1]

    with zipfile.ZipFile(path) as book:
        container = ElementTree.fromstring(book.read("META-INF/container.xml"))
        opf_path = next(e.get("full-path") for e in container.iter() if local(e) == "rootfile")
        opf = ElementTree.fromstring(book.read(opf_path))
        manifest = {e.get("id"): e.get("href") for e in opf.iter() if local(e) == "item"}
        spine = [e.get("idref") for e in opf.iter() if local(e) == "itemref"]
        names = set(book.namelist())

        sections = []
        for number, item in enumerate(spine):
            href = manifest.get(item)
            if not href:
                continue
            name = posixpath.normpath(posixpath.join(posixpath.dirname(opf_path), href.split("#")[0]))
            if name not in names:
                name = unquote(name)
            if name not in names:
                continue
            blocks = parse_blocks(_decode(book.read(name)))
            if blocks:
                sections.append((number, blocks))
    return sections


def file_sections(path, fmt, converter):
    if fmt in DIRECT:
        return epub_sections(path)
    if not converter:
        raise RuntimeError("ebook-convert not found")
    with tempfile.TemporaryDirectory() as tmp:
        # A fixed input name, so a title starting with "-" isn't read as an option.
        source = os.path.join(tmp, "book." + fmt.lower())
        shutil.copyfile(path, source)
        output = os.path.join(tmp, "out.epub")
        subprocess.run([converter, source, output], check=True, capture_output=True, timeout=900)
        return epub_sections(output)


def _read_only(path):
    return sqlite3.connect(f"{Path(path).resolve().as_uri()}?mode=ro", uri=True)


def highlighted_files(library):
    """{(book_id, format): file path or None} for every highlighted book.

    If the highlight's own format is no longer there, another of the book's formats is used.
    """
    with closing(_read_only(os.path.join(library, "metadata.db"))) as conn:
        wanted = conn.execute(
            "SELECT DISTINCT book, format FROM annotations WHERE annot_type = 'highlight'"
            " AND IFNULL(JSON_EXTRACT(annot_data, '$.highlighted_text'), '') != ''"
        ).fetchall()
        files = {}
        for book_id, fmt in wanted:
            rows = conn.execute(
                "SELECT d.format, b.path, d.name FROM data d JOIN books b ON b.id = d.book WHERE d.book = ?",
                (book_id,),
            ).fetchall()
            rows.sort(key=lambda row: (row[0] != fmt, row[0] not in DIRECT))
            paths = (os.path.join(library, folder, f"{name}.{f.lower()}") for f, folder, name in rows)
            files[(book_id, fmt)] = next((p for p in paths if os.path.isfile(p)), None)
    return files


def extract(library, out, converter=None, log=print):
    """Bring `out` up to date with the library. Returns (extracted, unchanged, failed)."""
    files = highlighted_files(library)
    os.makedirs(os.path.dirname(os.path.abspath(out)), exist_ok=True)
    extracted, unchanged, failed = 0, 0, []
    with closing(sqlite3.connect(out)) as conn:
        conn.executescript(context.SCHEMA)
        stored = {
            (book_id, fmt): tuple(rest)
            for book_id, fmt, *rest in conn.execute(
                "SELECT book_id, format, source_size, source_mtime, version FROM books")
        }

        def forget(key):
            conn.execute("DELETE FROM sections WHERE book_id = ? AND format = ?", key)
            conn.execute("DELETE FROM books WHERE book_id = ? AND format = ?", key)

        removed = [key for key in stored if key not in files]
        for key in removed:
            forget(key)
        conn.commit()

        for count, (key, path) in enumerate(sorted(files.items()), start=1):
            if path is None:
                failed.append((key, "no file"))
                continue
            info = os.stat(path)
            stamp = (info.st_size, info.st_mtime, context.EXTRACTOR_VERSION)
            if stored.get(key) == stamp:
                unchanged += 1
                continue
            fmt = os.path.splitext(path)[1][1:].upper()
            try:
                sections = file_sections(path, fmt, converter)
                if not sections:
                    raise ValueError("no text")
            except Exception as error:  # a bad book (DRM, broken zip) mustn't stop the others
                failed.append((key, type(error).__name__))
                continue
            forget(key)
            conn.executemany(
                "INSERT INTO sections (book_id, format, spine_index, blocks) VALUES (?, ?, ?, ?)",
                [(*key, number, context.pack_blocks(blocks)) for number, blocks in sections],
            )
            conn.execute("INSERT INTO books VALUES (?, ?, ?, ?, ?)", (*key, *stamp))
            conn.commit()  # a later failure or Ctrl+C keeps what is already done
            extracted += 1
            log(f"  [{count}/{len(files)}] book {key[0]} ({key[1]})")

        if removed or extracted:
            conn.execute("VACUUM")
    return extracted, unchanged, failed


def coverage(library, out):
    """How many of the library's highlights can be found in the extracted text."""
    with closing(_read_only(os.path.join(library, "metadata.db"))) as conn:
        rows = conn.execute(
            "SELECT book, format, JSON_EXTRACT(annot_data, '$.highlighted_text'),"
            " JSON_EXTRACT(annot_data, '$.spine_index'), JSON_EXTRACT(annot_data, '$.start_cfi')"
            " FROM annotations WHERE annot_type = 'highlight'"
            " AND IFNULL(JSON_EXTRACT(annot_data, '$.highlighted_text'), '') != ''"
            " ORDER BY book, format"
        ).fetchall()
    counts = {}
    loaded_key, sections = None, []
    with closing(_read_only(out)) as conn:
        for book_id, fmt, text, spine_index, start_cfi in rows:
            if (book_id, fmt) != loaded_key:
                loaded_key, sections = (book_id, fmt), context.Book(context.load_sections(conn, book_id, fmt))
            found = context.locate(sections, text, spine_index, start_cfi) if sections else None
            outcome = "no book text" if not sections else "not found" if not found else \
                "exact" if found["exact"] else "approximate"
            per_format = counts.setdefault(fmt, {})
            per_format[outcome] = per_format.get(outcome, 0) + 1
            if found and found["spine_index"] == spine_index:
                per_format["in the section the position names"] = \
                    per_format.get("in the section the position names", 0) + 1
    return counts


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--library", required=True, help="Calibre library folder")
    parser.add_argument("--out", default="data/context.db")
    parser.add_argument("--report", action="store_true", help="count how many highlights can be located")
    args = parser.parse_args()
    library = os.path.expanduser(args.library)
    if not os.path.isfile(os.path.join(library, "metadata.db")):
        sys.exit(f"No metadata.db in {library}")

    converter = shutil.which("ebook-convert") or (MAC_CONVERTER if os.path.exists(MAC_CONVERTER) else None)
    extracted, unchanged, failed = extract(library, args.out, converter)
    print(f"Book text: {extracted} extracted, {unchanged} unchanged, {len(failed)} failed"
          f" -> {args.out} ({os.path.getsize(args.out) / 1e6:.1f} MB)")
    for (book_id, fmt), reason in failed:
        print(f"  no context for book {book_id} ({fmt}): {reason}")
    if args.report:
        for fmt, counts in sorted(coverage(library, args.out).items()):
            print(fmt, counts)


if __name__ == "__main__":
    main()
