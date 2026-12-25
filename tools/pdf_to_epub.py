"""Convert a PDF to a reflowable EPUB, and move the highlights made on it in Readest.

    python3 -m tools.pdf_to_epub --title "Some book" -o ~/Desktop
    python3 -m tools.pdf_to_epub --library readest-backup.zip --title "Some book"
    python3 -m tools.pdf_to_epub book.pdf --annotations book-annotations.json

Writes <title>.epub and <title>-annotations.json. Open the EPUB in Readest, then use
Import Annotations > Readest on the second file. Highlights, their colors and notes
appear at the same words. The Readest library is only read, never changed.

Readest keeps highlights outside the book file, each with an address (a CFI) that names
a PDF page and a place in its text layer. That address means nothing in an EPUB, so every
highlight is found again by its text on its page, and gets a new address. The finished
files are then read back and each address is checked against its text.

Prints counts and page numbers, never text from the book.
"""
import argparse
import bisect
import difflib
import hashlib
import json
import os
import posixpath
import re
import statistics
import sys
import time
import unicodedata
import uuid
import zipfile
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from xml.etree import ElementTree as ET

XHTML = "http://www.w3.org/1999/xhtml"
EPUB = "http://www.idpf.org/2007/ops"
OPF = "http://www.idpf.org/2007/opf"
DC = "http://purl.org/dc/elements/1.1/"
CONTAINER = "urn:oasis:names:tc:opendocument:xmlns:container"

for _prefix, _uri in (("", XHTML), ("epub", EPUB), ("dc", DC), ("opf", OPF)):
    ET.register_namespace(_prefix, _uri)

CSS = """body { line-height: 1.5; }
p { margin: 0; text-indent: 1.3em; }
p.first, p.note { text-indent: 0; }
p.note { font-size: 0.85em; margin: 0.5em 0; }
h1, h2, h3 { line-height: 1.25; margin: 1.5em 0 0.8em; text-align: left; }
figure { margin: 1em 0; text-align: center; }
img { max-width: 100%; }
"""

SENTENCE_END = re.compile(r"[.!?:…][\"'”’»)\]]*$")
PAGE_NUMBER = re.compile(r"^\W*(?:page\s+)?(\d{1,4}|[ivxlc]{1,7})\W*$", re.I)
CHAPTER = re.compile(r"^(chapter|part|book|fejezet|prologue|epilogue)\b.{0,60}$", re.I)
CONTROL = re.compile("[\x00-\x08\x0b\x0c\x0e-\x1f\ufffe\uffff]")
LOOSE_ACCENTS = {"¨": "\u0308", "ˆ": "\u0302", "˜": "\u0303", "ˇ": "\u030c", "˝": "\u030b"}
HYPHENS = "-\u00ad\u2010\u2011"
# Below this many characters a page on average, the PDF is a scan
SCAN_CHARS = 40
MAX_CHAPTER = 250_000


class ConversionError(Exception):
    """Something the person running the tool has to sort out."""


# ---------------------------------------------------------------- Readest library

def fold(text):
    text = unicodedata.normalize("NFKD", text or "").casefold()
    return " ".join("".join(c for c in text if not unicodedata.combining(c)).split())


def default_libraries():
    """Where Readest's desktop apps keep their data."""
    home = Path.home()
    name = "com.bilingify.readest"
    return [
        home / "Library/Application Support" / name,
        home / "Library/Containers" / name / "Data/Library/Application Support" / name,
        Path(os.environ.get("XDG_DATA_HOME", home / ".local/share")) / name,
        home / ".var/app" / name / "data" / name,
        Path(os.environ.get("APPDATA", home / "AppData/Roaming")) / name,
    ]


class Library:
    """A Readest library: its Books folder, or a backup zip with the same layout."""

    def __init__(self, path):
        self.path = Path(path).expanduser()
        self.zip = None
        if self.path.is_file():
            if not zipfile.is_zipfile(self.path):
                raise ConversionError(f"{self.path} is neither a folder nor a Readest backup zip.")
            self.zip = zipfile.ZipFile(self.path)
            if "library.json" not in self.zip.namelist():
                raise ConversionError(f"{self.path} has no library.json, so it isn't a Readest backup.")
            return
        for folder in (self.path, self.path / "Books", self.path / "Readest/Books"):
            if (folder / "library.json").is_file():
                self.path = folder
                return
        raise ConversionError(f"No library.json under {self.path}.")

    @classmethod
    def find(cls):
        tried = default_libraries()
        for path in tried:
            try:
                return cls(path)
            except ConversionError:
                continue
        raise ConversionError(
            "No Readest library on this machine. Pass --library with Readest's data folder "
            "or a backup zip (Readest: Advanced Settings > Backup & Restore).")

    def read(self, name):
        try:
            return self.zip.read(name) if self.zip else (self.path / name).read_bytes()
        except (KeyError, FileNotFoundError):
            return None

    def files_of(self, book_hash):
        if self.zip:
            return [n for n in self.zip.namelist() if n.startswith(book_hash + "/")]
        folder = self.path / book_hash
        return [f"{book_hash}/{p.name}" for p in folder.iterdir()] if folder.is_dir() else []

    def find_book(self, title):
        books = [b for b in json.loads(self.read("library.json"))
                 if b.get("format") == "PDF" and not b.get("deletedAt")]
        wanted = fold(title)
        names = [(b, [fold(b.get(k)) for k in ("title", "sourceTitle", "originalFilename")]) for b in books]
        found = [b for b, n in names if wanted in n or wanted + ".pdf" in n]
        found = found or [b for b, n in names if any(wanted in x for x in n)]
        if not found:
            raise ConversionError(f"No PDF called “{title}” among the {len(books)} PDFs in this library.")
        if len(found) > 1:
            listing = "\n".join(f"  {b['hash']}  {b.get('title')}" for b in found)
            raise ConversionError(f"More than one PDF matches; pass --hash with one of these:\n{listing}")
        return found[0]

    def book_by_hash(self, book_hash):
        for book in json.loads(self.read("library.json")):
            if book.get("hash") == book_hash:
                return book
        raise ConversionError(f"No book {book_hash} in this library.")

    def pdf_bytes(self, book):
        for name in self.files_of(book["hash"]):
            if name.lower().endswith(".pdf"):
                return self.read(name)
        # Books read in place are not copied into the library
        path = book.get("filePath")
        if path and Path(path).is_file():
            return Path(path).read_bytes()
        raise ConversionError("The library lists this book but has no file for it. Download it in Readest first.")

    def notes(self, book):
        raw = self.read(f"{book['hash']}/config.json")
        notes = (json.loads(raw).get("booknotes") or []) if raw else []
        ink = self.read(f"{book['hash']}/ink.json")
        return notes, bool(ink)


def partial_md5(data):
    """Readest's id for a book file."""
    digest = hashlib.md5()
    for i in range(-1, 11):
        # JavaScript shifts by the count modulo 32, so its first sample, 1024 << -2, is at 0
        start = 1024 << (2 * i) if i >= 0 else 0
        if start >= len(data):
            break
        digest.update(data[start:start + 1024])
    return digest.hexdigest()


# ---------------------------------------------------------------- Reading the PDF

@dataclass
class Run:
    """Text in one style from one place. `order` is about how many text layer nodes come before it."""
    text: str
    style: tuple = ()
    page: int = 0
    order: int = 0


@dataclass
class Line:
    runs: list
    box: tuple
    size: float
    page: int

    @property
    def text(self):
        return "".join(r.text for r in self.runs)


@dataclass
class Block:
    kind: str  # p, note, h, image
    page: int
    runs: list = field(default_factory=list)
    size: float = 0
    top: float = 0
    level: int = 0
    # Whether its last line runs to the right margin, and its first starts at the left one
    open_end: bool = False
    open_start: bool = False
    image: str = ""

    @property
    def text(self):
        return "".join(r.text for r in self.runs)


def clean(text):
    """Without control characters, and with TeX's loose accents (¨ı) put on their letters."""
    text = CONTROL.sub("", text).replace("\u00a0", " ")
    return re.sub("([¨ˆ˜ˇ˝])([A-Za-zı])", lambda m: unicodedata.normalize(
        "NFC", m[2].replace("ı", "i") + LOOSE_ACCENTS[m[1]]), text)


def span_style(span):
    flags, font = span["flags"], span["font"].lower()
    style = []
    if flags & 16 or "bold" in font:
        style.append("b")
    if flags & 2 or "italic" in font or "oblique" in font:
        style.append("i")
    if flags & 1:
        style.append("sup")
    return tuple(style)


def read_page(page, number, stats):
    """A page's lines and images, in the PDF's own order."""
    import pymupdf

    flags = pymupdf.TEXT_PRESERVE_WHITESPACE | pymupdf.TEXT_PRESERVE_IMAGES
    items, order = [], 0
    # Unclipped: a line may run past the page's edge, and Readest reads all of it
    for block in page.get_text("dict", flags=flags, clip=pymupdf.INFINITE_RECT())["blocks"]:
        if block["type"] == 1:
            items.append(block)
            continue
        for raw in block["lines"]:
            runs = []
            for span in raw["spans"]:
                text = clean(span["text"])
                if text:
                    runs.append(Run(text, span_style(span), number, order))
                order += 1
            order += 1  # pdf.js ends each line with a <br>
            if not "".join(r.text for r in runs).strip() or not page.rect.intersects(raw["bbox"]):
                continue
            if abs(raw["dir"][1]) > 0.1:
                stats["rotated"] += 1
                continue
            sizes = Counter()
            for span in raw["spans"]:
                sizes[round(span["size"] * 2) / 2] += len(span["text"].strip())
            line = Line(runs, tuple(raw["bbox"]), sizes.most_common(1)[0][0], number)
            last = items[-1] if items and isinstance(items[-1], Line) else None
            if last and same_row(last, line):
                last.runs += [Run(" ", (), number, runs[0].order)] + runs
                last.box = (last.box[0], min(last.box[1], line.box[1]), line.box[2], max(last.box[3], line.box[3]))
            else:
                items.append(line)
    return items


def same_row(a, b):
    overlap = min(a.box[3], b.box[3]) - max(a.box[1], b.box[1])
    height = min(a.box[3] - a.box[1], b.box[3] - b.box[1])
    gap = b.box[0] - a.box[2]
    # A wider gap is a second column, not a word space
    return overlap > 0.6 * height and -1 <= gap < 3 * max(a.size, b.size)


def page_furniture(pages, heights):
    """The running headers, footers and page numbers: ids of the lines to leave out."""
    edges = []  # (line, page, place)
    for number, items in enumerate(pages):
        lines = sorted((x for x in items if isinstance(x, Line)), key=lambda x: x.box[1])
        height = heights[number]
        top = [x for x in lines if x.box[3] < height * 0.12][:2]
        bottom = [x for x in lines if x.box[1] > height * 0.88][-2:]
        edges += [(x, number, "top") for x in top] + [(x, number, "bottom") for x in bottom]

    drop, repeated, numbered = set(), defaultdict(list), defaultdict(list)
    for line, number, place in edges:
        text = fold(line.text)
        match = PAGE_NUMBER.match(text)
        if match:
            value = match[1]
            offset = int(value) - number if value.isdigit() else "roman"
            numbered[place, offset].append(line)
        else:
            # Chapter titles beside a page number differ only in the number
            repeated[place, re.sub(r"\d+", "#", text)].append(line)
    for group in list(numbered.values()) + list(repeated.values()):
        # A short document repeats less
        if len(group) >= (3 if len(pages) > 4 else 2):
            drop.update(id(line) for line in group)
    return drop


def split_columns(lines):
    """Cut a page's lines where the text jumps back up or across: columns, sidebars."""
    flows = []
    for line in lines:
        last = flows[-1][-1] if flows else None
        across = last and (line.box[0] >= last.box[2] or line.box[2] <= last.box[0])
        if not last or line.box[1] < last.box[1] - last.size or (across and line.box[1] < last.box[3]):
            flows.append([])
        flows[-1].append(line)
    return flows


def paragraphs(lines, body_size, vocabulary):
    """Group the lines of one column into blocks."""
    left = statistics.mode(round(x.box[0]) for x in lines)
    left = min(left, min((x.box[0] for x in lines if len(x.text) > 30), default=left))
    right = max(x.box[2] for x in lines)
    width = max(right - left, 1)
    gaps = [b.box[1] - a.box[1] for a, b in zip(lines, lines[1:]) if abs(a.size - b.size) < 0.6]
    gaps = [g for g in gaps if g > 0]
    usual = statistics.median(gaps) if gaps else body_size * 1.3

    groups = []
    for line in lines:
        last = groups[-1][-1] if groups else None
        starts = last is None
        if last:
            step = line.box[1] - last.box[1]
            indented = line.box[0] > left + 0.7 * line.size
            hanging = indented and last.box[0] > left + 0.7 * line.size
            short = last.box[2] < right - 0.12 * width
            # A title over two lines is centered or loosely set, so its lines need only be close
            title = min(line.size, last.size) >= body_size * 1.15 and step < 1.7 * line.size
            starts = abs(line.size - last.size) >= 1 if title else (
                abs(line.size - last.size) >= 1
                or step > max(usual * 1.35, usual + 3)
                or (indented and not hanging)
                or (short and SENTENCE_END.search(last.text.strip()))
                or is_bold(line) != is_bold(last) and (is_bold(line) or short)
            )
        if starts:
            groups.append([])
        groups[-1].append(line)

    blocks = []
    for group in groups:
        first, last = group[0], group[-1]
        size = max(group, key=lambda x: len(x.text)).size
        block = Block("p", first.page, join_lines(group, vocabulary), size, first.box[1])
        text = block.text
        short = len(text) <= 160 and len(group) <= 4
        large = size >= body_size * 1.15
        # Bold alone counts only when the line stands by itself
        bold = all(is_bold(x) for x in group) and not SENTENCE_END.search(text)
        if short and re.search(r"\w", text) and (large or bold or CHAPTER.match(text) and len(group) == 1
                                                 and not SENTENCE_END.search(text)):
            block.kind = "h"
        elif size <= body_size * 0.88:
            block.kind = "note"
        block.open_end = last.box[2] >= right - 0.12 * width
        block.open_start = first.box[0] <= left + 0.7 * first.size
        blocks.append(block)
    return blocks


def is_bold(line):
    return all("b" in r.style for r in line.runs if r.text.strip())


def join_lines(lines, vocabulary):
    runs = []
    for line in lines:
        append_runs(runs, line.runs, vocabulary)
    return runs


def append_runs(runs, more, vocabulary):
    """Add a line to a paragraph, undoing the hyphen the line break put into a word."""
    more = [Run(r.text, r.style, r.page, r.order) for r in more]
    if not runs:
        runs += more
        return
    before, after = "".join(r.text for r in runs[-3:]).rstrip(), "".join(r.text for r in more).lstrip()
    head = re.search(rf"(\w+)[{HYPHENS}]$", before)
    tail = re.match(r"\w+", after)
    if head and tail and (after[0].islower() or before[-1] == "\u00ad"):
        while runs and not runs[-1].text.rstrip():
            runs.pop()
        joined, written = (head[1] + tail[0]).casefold(), f"{head[1]}-{tail[0]}".casefold()
        keep = before[-1] != "\u00ad" and vocabulary[written] > vocabulary[joined]
        text = runs[-1].text.rstrip()
        runs[-1].text = text if keep else text[:-1]
        more[0].text = more[0].text.lstrip()
    elif not before.endswith(("—", "–")):
        runs.append(Run(" ", (), more[0].page, more[0].order))
    runs += more


def read_pdf(data, stats):
    """The whole PDF as a list of blocks, plus its images."""
    import pymupdf

    try:
        doc = pymupdf.open(stream=data, filetype="pdf")
    except Exception as error:
        raise ConversionError(f"Can't read this PDF: {error}") from error
    if doc.needs_pass:
        raise ConversionError("This PDF needs a password. Save a copy without one first.")

    pages = [read_page(page, i, stats) for i, page in enumerate(doc)]
    lines = [x for items in pages for x in items if isinstance(x, Line)]
    characters = sum(len(x.text) for x in lines)
    if characters < SCAN_CHARS * len(pages):
        raise ConversionError(
            f"This PDF is a scan: {characters} characters of text on {len(pages)} pages. "
            "Run it through OCR first (ocrmypdf in.pdf out.pdf), then convert the result.")

    sizes, vocabulary = Counter(), Counter()
    for line in lines:
        sizes[line.size] += len(line.text)
        # Hyphenated words inside lines are really spelled so
        vocabulary.update(w.casefold() for w in re.findall(r"\w+(?:-\w+)*", line.text.strip().rstrip(HYPHENS)))
    body_size = sizes.most_common(1)[0][0]
    drop = page_furniture(pages, [p.rect.height for p in doc])
    stats["furniture"] = len(drop)

    blocks, images = [], {}
    for number, items in enumerate(pages):
        pending = []

        def flush():
            for flow in split_columns(pending):
                add_blocks(blocks, paragraphs(flow, body_size, vocabulary), vocabulary)
            pending.clear()

        area = abs(doc[number].rect)
        for item in items:
            if isinstance(item, Line):
                if id(item) not in drop:
                    pending.append(item)
                continue
            x0, y0, x1, y1 = item["bbox"]
            covers = (x1 - x0) * (y1 - y0) / area
            # The first page's picture becomes the cover; specks and rules are decoration
            if covers < 0.005 or (number == 0 and covers > 0.6):
                continue
            name = add_image(images, item)
            if name:
                flush()
                blocks.append(Block("image", number, top=y0, image=name))
        flush()
        if len(doc[number].get_drawings()) > 40:
            stats["drawings"].append(number + 1)

    cover = doc[0].get_pixmap(dpi=130, alpha=False).tobytes("jpeg")
    return doc, [b for b in blocks if b.kind == "image" or b.text.strip()], images, cover


def add_image(images, item):
    import pymupdf

    data, ext = item["image"], item["ext"].lower()
    if ext not in ("png", "jpeg", "jpg", "gif"):
        try:
            data, ext = pymupdf.Pixmap(pymupdf.csRGB, pymupdf.Pixmap(data)).tobytes("png"), "png"
        except Exception:
            return None
    name = f"images/{hashlib.sha1(data).hexdigest()[:12]}.{'jpg' if ext == 'jpeg' else ext}"
    images[name] = data
    return name


def add_blocks(blocks, new, vocabulary):
    """Add a page or column, joining a paragraph that runs over from the one before.

    Footnotes at the foot of the earlier one then come after the paragraph.
    """
    before = next((b for b in reversed(blocks) if b.kind != "note"), None)
    after = next((b for b in new if b.kind != "note"), None)
    if before and after and before.kind == after.kind == "p" and abs(before.size - after.size) < 1:
        text, following = before.text.strip(), after.text.strip()
        ended = SENTENCE_END.search(text)
        if (not ended and following[:1].islower()) or (before.open_end and after.open_start):
            append_runs(before.runs, after.runs, vocabulary)
            before.open_end = after.open_end
            new = [b for b in new if b is not after]
    blocks.extend(new)


# ---------------------------------------------------------------- Chapters

@dataclass
class Chapter:
    title: str
    blocks: list
    # Lines for the contents: (level, title, id of the heading or "")
    entries: list = field(default_factory=list)


def squeezed_title(text):
    return re.sub(r"\W+", "", fold(text))


def make_chapters(doc, blocks, title):
    """Split at the PDF's own outline if it has one, else at the largest headings."""
    levels = sorted({b.size for b in blocks if b.kind == "h"}, reverse=True)
    for block in blocks:
        if block.kind == "h":
            block.level = min(levels.index(block.size) + 1, 3)

    starts = {}  # index of a block: [(level, title)]
    outline = [(level, name.strip(), page - 1) for level, name, page in doc.get_toc() if page > 0 and name.strip()]
    for level, name, page in outline:
        wanted = squeezed_title(name)
        on_page = [i for i, b in enumerate(blocks) if b.page == page and b.kind != "image"]
        index = next((i for i in on_page if blocks[i].kind == "h" and wanted
                      and (squeezed_title(blocks[i].text) in wanted or wanted in squeezed_title(blocks[i].text))
                      and squeezed_title(blocks[i].text)), None)
        if index is None:
            index = next((i for i, b in enumerate(blocks) if b.page >= page), None)
        if index is not None:
            starts.setdefault(index, []).append((level, name))
    if not outline:
        headings = [i for i, b in enumerate(blocks) if b.kind == "h"]
        # The largest size used more than once; a size used once is the book's title
        counts = Counter(blocks[i].size for i in headings)
        repeated = [size for size in levels if counts[size] > 1]
        chapter_size = repeated[0] if repeated else (levels[0] if levels else 0)
        for i in headings:
            if blocks[i].size >= chapter_size or CHAPTER.match(blocks[i].text.strip()):
                # "Chapter 1" and the title under it start one chapter
                if i - 1 in starts and blocks[i - 1].page == blocks[i].page:
                    level, name = starts[i - 1][0]
                    starts[i - 1] = [(level, f"{name} {blocks[i].text.strip()}")]
                else:
                    starts[i] = [(1, " ".join(blocks[i].text.split()))]

    chapters, size = [Chapter(title, [])], 0
    for i, block in enumerate(blocks):
        here = starts.get(i, [])
        if (here and min(level for level, _ in here) <= 2 or size > MAX_CHAPTER) and chapters[-1].blocks:
            chapters.append(Chapter(here[0][1] if here else chapters[-1].title, []))
            size = 0
        elif here and not chapters[-1].blocks:
            chapters[-1].title = here[0][1]
        for level, name in here:
            anchor = f"s{i}" if chapters[-1].blocks else ""
            chapters[-1].entries.append((level, name, anchor))
        chapters[-1].blocks.append((f"s{i}", block))
        size += len(block.text)
    return [c for c in chapters if c.blocks]


# ---------------------------------------------------------------- Writing the EPUB

@dataclass
class Segment:
    """Part of one text node: where it is in its chapter, and the PDF page it came from."""
    chapter: int
    path: tuple  # CFI steps from <html> to the text node
    offset: int
    text: str
    page: int
    order: int
    block: int


def q(name, space=XHTML):
    return f"{{{space}}}{name}"


def utf16(text):
    """CFI offsets count as JavaScript does, where an emoji is two."""
    return len(text) + sum(ord(c) > 0xFFFF for c in text)


def tidy(runs):
    """Runs with single spaces and none at either end."""
    out, space = [], True
    for run in runs:
        text = re.sub(r"\s+", " ", run.text)
        if space:
            text = text.lstrip()
        if text:
            out.append(Run(text, run.style, run.page, run.order))
            space = text.endswith(" ")
    while out and not out[-1].text.rstrip():
        out.pop()
    if out:
        out[-1].text = out[-1].text.rstrip()
    return out


def chapter_document(index, chapter, language):
    """A chapter's XHTML and the segments saying where each piece of text went."""
    html = ET.Element(q("html"), {"{http://www.w3.org/XML/1998/namespace}lang": language, "lang": language})
    head = ET.SubElement(html, q("head"))
    ET.SubElement(head, q("title")).text = chapter.title
    ET.SubElement(head, q("link"), rel="stylesheet", type="text/css", href="style.css")
    body = ET.SubElement(html, q("body"))
    body.text = "\n"
    anchors = {anchor for _, _, anchor in chapter.entries if anchor}

    segments, previous = [], None
    for place, (name, block) in enumerate(chapter.blocks, 1):
        if block.kind == "image":
            element = ET.SubElement(body, q("figure"))
            ET.SubElement(element, q("img"), src=block.image, alt="")
        else:
            tag = f"h{block.level}" if block.kind == "h" else "p"
            element = ET.SubElement(body, q(tag))
            if block.kind == "note":
                element.set("class", "note")
            elif block.kind == "p" and previous != "p":
                element.set("class", "first")
            fill(element, tidy(block.runs), block.kind == "h", (4, 2 * place), segments, index, place)
        if name in anchors:
            element.set("id", name)
        element.tail = "\n"
        previous = block.kind
    return html, segments


def fill(element, runs, heading, base, segments, chapter, place):
    """Write runs into an element, noting the CFI path of each."""
    child, style_now, length = None, (), 0
    for run in runs:
        style = tuple(s for s in run.style if not (heading and s == "b"))
        if style != style_now:
            length = 0
            style_now = style
            if style:
                child = inner = ET.SubElement(element, q(style[0]))
                for tag in style[1:]:
                    inner = ET.SubElement(inner, q(tag))
        count = len(element)
        if style:
            inner.text = (inner.text or "") + run.text
            path = base + (2 * count,) + (2,) * (len(style) - 1) + (1,)
        else:
            if child is None:
                element.text = (element.text or "") + run.text
            else:
                child.tail = (child.tail or "") + run.text
            path = base + (2 * count + 1,)
        segments.append(Segment(chapter, path, length, run.text, run.page, run.order, place))
        length += utf16(run.text)


def serialize(root):
    return b'<?xml version="1.0" encoding="utf-8"?>\n' + ET.tostring(root, encoding="utf-8")


def contents(chapters, title, language):
    html = ET.Element(q("html"), {"lang": language})
    ET.SubElement(ET.SubElement(html, q("head")), q("title")).text = title
    nav = ET.SubElement(ET.SubElement(html, q("body")), q("nav"), {q("type", EPUB): "toc"})
    ET.SubElement(nav, q("h1")).text = title
    stack = [(0, ET.SubElement(nav, q("ol")))]
    for index, chapter in enumerate(chapters):
        for level, name, anchor in chapter.entries or [(1, chapter.title, "")]:
            while len(stack) > 1 and stack[-1][0] >= level:
                stack.pop()
            parent = stack[-1][1]
            if parent.tag != q("ol"):  # an entry that gets its first child
                parent = ET.SubElement(parent, q("ol")) if parent.find(q("ol")) is None else parent.find(q("ol"))
            item = ET.SubElement(parent, q("li"))
            href = f"c{index + 1:03}.xhtml" + (f"#{anchor}" if anchor else "")
            ET.SubElement(item, q("a"), href=href).text = name
            stack.append((level, item))
    return html


def package(identifier, title, author, language, chapters, images):
    root = ET.Element(q("package", OPF), {"version": "3.0", "unique-identifier": "id"})
    metadata = ET.SubElement(root, q("metadata", OPF))
    ET.SubElement(metadata, q("identifier", DC), id="id").text = identifier
    ET.SubElement(metadata, q("title", DC)).text = title
    ET.SubElement(metadata, q("language", DC)).text = language
    if author:
        ET.SubElement(metadata, q("creator", DC)).text = author
    ET.SubElement(metadata, q("meta", OPF), property="dcterms:modified").text = (
        datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"))
    ET.SubElement(metadata, q("meta", OPF), name="cover", content="cover")

    manifest = ET.SubElement(root, q("manifest", OPF))

    def item(name, href, media, **more):
        ET.SubElement(manifest, q("item", OPF), {"id": name, "href": href, "media-type": media, **more})

    item("nav", "nav.xhtml", "application/xhtml+xml", properties="nav")
    item("css", "style.css", "text/css")
    item("cover", "cover.jpg", "image/jpeg", properties="cover-image")
    for i, name in enumerate(sorted(images)):
        item(f"i{i}", name, {"jpg": "image/jpeg"}.get(name[-3:], f"image/{name[-3:]}"))
    # Highlight addresses count <spine> as the third child, and its items in order
    spine = ET.SubElement(root, q("spine", OPF))
    for i in range(len(chapters)):
        item(f"c{i + 1:03}", f"c{i + 1:03}.xhtml", "application/xhtml+xml")
        ET.SubElement(spine, q("itemref", OPF), idref=f"c{i + 1:03}")
    return root


def write_epub(path, opf, nav, documents, images, cover):
    container = (f'<?xml version="1.0"?>\n<container version="1.0" xmlns="{CONTAINER}"><rootfiles>'
                 '<rootfile full-path="OEBPS/content.opf" media-type="application/oebps-package+xml"/>'
                 "</rootfiles></container>")
    partial = path.with_name(path.name + ".part")
    with zipfile.ZipFile(partial, "w", zipfile.ZIP_DEFLATED) as book:
        book.writestr("mimetype", "application/epub+zip", zipfile.ZIP_STORED)
        book.writestr("META-INF/container.xml", container)
        book.writestr("OEBPS/content.opf", serialize(opf))
        book.writestr("OEBPS/nav.xhtml", serialize(nav))
        book.writestr("OEBPS/style.css", CSS)
        book.writestr("OEBPS/cover.jpg", cover)
        for i, document in enumerate(documents):
            book.writestr(f"OEBPS/c{i + 1:03}.xhtml", serialize(document))
        for name, data in images.items():
            book.writestr(f"OEBPS/{name}", data)
    partial.replace(path)


# ---------------------------------------------------------------- Highlights

def squeeze(text):
    """Text without what differs between two readings of a PDF: spaces, hyphens, ligatures, accents.

    Returns the text left and, for each of its characters, the index it had.
    """
    out, where = [], []
    for i, char in enumerate(text):
        for c in unicodedata.normalize("NFKD", char).replace("ı", "i"):
            if not c.isspace() and c not in HYPHENS and not unicodedata.combining(c) and c.isprintable():
                out.append(c)
                where.append(i)
    return "".join(out), where


class PageText:
    """One PDF page's text as it is in the EPUB, for finding highlights in."""

    def __init__(self, segments):
        self.segments = segments
        self.starts, position = [], 0
        for segment in segments:
            self.starts.append(position)
            position += len(segment.text)
        self.squeezed, self.where = squeeze("".join(s.text for s in segments))

    def at(self, position):
        i = bisect.bisect_right(self.starts, position) - 1
        return i, position - self.starts[i]

    def distance(self, position, near):
        """How unlikely it is that a character is the one at `near`: (node, characters into it)."""
        i, offset = self.at(position)
        # Most nodes are whole lines in both readings, so the same offset is a strong sign
        return abs(self.segments[i].order - near[0]) + (0 if abs(offset - near[1]) <= 1 else 6)

    def find(self, text, near=None):
        """(first, last character, exact, whether another place is about as likely), or None."""
        wanted, _ = squeeze(text)
        if not wanted:
            return None
        found, start = [], self.squeezed.find(wanted)
        while start >= 0:
            found.append(start)
            start = self.squeezed.find(wanted, start + 1)
        if found:
            unsure = len(found) > 1
            if unsure and near:
                away = {start: self.distance(self.where[start], near) for start in found}
                found.sort(key=away.get)
                unsure = away[found[0]] > 2 or away[found[1]] < 2 * away[found[0]] + 3
            best = found[0]
            return self.where[best], self.where[best + len(wanted) - 1], True, unsure
        # Close enough: the selection took in a page number, or a character was read differently
        matcher = difflib.SequenceMatcher(None, self.squeezed, wanted, autojunk=False)
        parts = [m for m in matcher.get_matching_blocks() if m.size >= min(6, len(wanted))]
        if not parts:
            return None
        first, last = parts[0].a, parts[-1].a + parts[-1].size - 1
        matched = sum(m.size for m in parts)
        if matched < 0.8 * len(wanted) or last - first + 1 > 1.25 * len(wanted):
            return None
        return self.where[first], self.where[last], False, False


def cfi_page(cfi):
    """(page index, (text layer node, characters into it) or None) from a CFI Readest made for a PDF."""
    match = re.match(r"epubcfi\(/6/(\d+)", cfi or "")
    if not match or int(match[1]) % 2 or match[1] == "0":
        return None, None
    # Without the range, a comma and what follows: parent + start
    inner = cfi[8:-1].partition("!")[2].split(",")
    steps = [int(n) for n in re.findall(r"/(\d+)", re.sub(r"\[[^\]]*\]", "", "".join(inner[:2])))]
    # body, text layer, then the node in it
    offset = re.search(r":(\d+)", "".join(inner[:2]))
    near = (steps[2] // 2 - 1, int(offset[1]) if offset else 0) if len(steps) > 2 else None
    return int(match[1]) // 2 - 1, near


def make_cfi(start, end=None):
    """The address of a place or a range; each end is (segment, characters into it)."""
    def steps(place):
        segment, offset = place
        parts = [f"/{n}" for n in segment.path]
        parts[-1] += f":{segment.offset + utf16(segment.text[:offset])}"
        return parts

    base = f"/6/{2 * (start[0].chapter + 1)}!"
    a = steps(start)
    if end is None:
        return f"epubcfi({base}{''.join(a)})"
    b, shared = steps(end), 0
    while shared < min(len(a), len(b)) - 1 and a[shared] == b[shared]:
        shared += 1
    return f"epubcfi({base}{''.join(a[:shared])},{''.join(a[shared:])},{''.join(b[shared:])})"


def node_scale(notes, pages):
    """How many of our text layer nodes there are to one of Readest's.

    pdf.js cuts lines into nodes a little differently. The highlights whose text is on their
    page only once show by how much.
    """
    ratios = []
    for note in notes:
        number, near = cfi_page(note.get("cfi"))
        # Near the top of a page the difference says little
        if number not in pages or not near or near[0] < 10:
            continue
        found = pages[number].find(note.get("text") or "")
        if found and found[2] and not found[3]:
            segment, _ = pages[number].at(found[0])
            ratios.append(pages[number].segments[segment].order / near[0])
    return statistics.median(ratios) if ratios else 1


def convert_notes(notes, segments, stats):
    """Readest's notes on the PDF as entries for its annotations file."""
    by_page = defaultdict(list)
    for segment in segments:
        by_page[segment.page].append(segment)
    pages = {number: PageText(by_page[number]) for number in {cfi_page(n.get("cfi"))[0] for n in notes}
             if number in by_page}
    scale = node_scale(notes, pages)
    entries = []
    for note in notes:
        kind = note.get("type")
        if note.get("deletedAt"):
            continue
        if kind not in ("annotation", "excerpt", "bookmark"):
            stats["unsupported"] += 1
            continue
        stats["total"] += 1
        number, near = cfi_page(note.get("cfi"))
        near = near and (near[0] * scale, near[1])
        page = pages.get(number)
        base = {"type": kind, "note": note.get("note") or "",
                "createdAt": note.get("createdAt") or 0, "updatedAt": note.get("updatedAt") or 0}
        base.update({k: note[k] for k in ("style", "color") if note.get(k)})
        if kind == "bookmark":
            if page is None:
                stats["lost"].append((number, note.get("id")))
                continue
            base["text"] = note.get("text") or ""
            entries.append({"id": note["id"], "cfi": make_cfi((page.segments[0], 0)), **base})
            stats["moved"] += 1
            continue
        found = page.find(note.get("text") or "", near) if page else None
        if not found:
            stats["lost"].append((number, note.get("id")))
            continue
        first, last, exact, unsure = found
        if not exact:
            stats["approximate"].append(number + 1)
        elif unsure:
            stats["ambiguous"].append(number + 1)
        (i, start), (j, end) = page.at(first), page.at(last)
        # A highlight over a chapter's end becomes one in each chapter
        pieces = defaultdict(list)
        for segment in page.segments[i:j + 1]:
            pieces[segment.chapter].append(segment)
        for n, piece in enumerate(pieces.values()):
            a = (piece[0], start if piece[0] is page.segments[i] else 0)
            b = (piece[-1], end + 1 if piece[-1] is page.segments[j] else len(piece[-1].text))
            entry = {"id": note["id"] + (f"-{n + 1}" if n else ""), "cfi": make_cfi(a, b), **base}
            entry["text"] = text_between(piece, a[1], b[1])
            if n:
                entry["note"] = ""
            entries.append(entry)
        stats["moved"] += 1
    return entries


def text_between(piece, start, end):
    out, block = "", piece[0].block
    for segment in piece:
        text = segment.text
        if segment is piece[-1]:
            text = text[:end]
        if segment is piece[0]:
            text = text[start:]
        if segment.block != block:
            out, block = out + "\n", segment.block
        out += text
    return out


# ---------------------------------------------------------------- Checking the result

def text_nodes(element, path=()):
    """Every text node under an element, in document order, with its CFI path."""
    yield path + (1,), element.text or ""
    for i, child in enumerate(element, 1):
        yield from text_nodes(child, path + (2 * i,))
        yield path + (2 * i + 1,), child.tail or ""


def resolve(book, cfi):
    """The text a range CFI covers in a finished EPUB, read back from the file."""
    spine, _, rest = cfi[len("epubcfi("):-1].partition("!")
    parent, start, end = rest.split(",")
    opf = ET.fromstring(book.read("OEBPS/content.opf"))
    itemref = opf[2][int(spine.split("/")[2]) // 2 - 1]
    href = next(i.get("href") for i in opf[1] if i.get("id") == itemref.get("idref"))
    nodes = [(p, t) for p, t in text_nodes(ET.fromstring(book.read(posixpath.join("OEBPS", href))))]

    def place(address):
        steps, _, offset = address.partition(":")
        return tuple(int(n) for n in steps.split("/")[1:]), int(offset)

    (first, a), (last, b) = place(parent + start), place(parent + end)
    paths = [p for p, _ in nodes]
    i, j = paths.index(first), paths.index(last)
    texts = [t.encode("utf-16-le") for _, t in nodes[i:j + 1]]
    texts[-1] = texts[-1][:2 * b]
    texts[0] = texts[0][2 * a:]
    return b"".join(texts).decode("utf-16-le")


def check(epub, entries):
    """How many addresses don't cover the text they should."""
    wrong = 0
    with zipfile.ZipFile(epub) as book:
        for entry in entries:
            if entry["type"] == "bookmark":
                continue
            try:
                got = resolve(book, entry["cfi"])
            except (ValueError, IndexError, UnicodeDecodeError):
                got = ""
            wrong += " ".join(got.split()) != " ".join(entry["text"].split())
    return wrong


# ---------------------------------------------------------------- Command line

def convert(data, out, title=None, author=None, language=None, notes=()):
    """Convert, and return (path of the EPUB, path of the annotations or None, stats)."""
    stats = {"rotated": 0, "drawings": [], "furniture": 0, "total": 0, "moved": 0, "unsupported": 0,
             "lost": [], "approximate": [], "ambiguous": []}
    doc, blocks, images, cover = read_pdf(data, stats)
    title = title or (doc.metadata.get("title") or "").strip() or "Untitled"
    author = author or (doc.metadata.get("author") or "").strip()
    language = language or getattr(doc, "language", None) or "und"
    chapters = make_chapters(doc, blocks, title)
    documents, segments = [], []
    for i, chapter in enumerate(chapters):
        document, more = chapter_document(i, chapter, language)
        documents.append(document)
        segments += more
    entries = convert_notes(notes, segments, stats)

    used = {b.image for b in blocks if b.kind == "image"}
    images = {name: image for name, image in images.items() if name in used}
    identifier = f"urn:uuid:{uuid.uuid5(uuid.NAMESPACE_URL, 'pdf-to-epub:' + hashlib.sha256(data).hexdigest())}"
    out = Path(out).expanduser()
    out.mkdir(parents=True, exist_ok=True)
    stem = re.sub(r'[\\/:*?"<>|\x00-\x1f]+', "_", title).strip(" .")[:120] or "book"
    epub = out / f"{stem}.epub"
    write_epub(epub, package(identifier, title, author, language, chapters, images),
               contents(chapters, title, language), documents, images, cover)

    annotations = None
    if entries:
        annotations = out / f"{stem}-annotations.json"
        payload = {
            "$format": "readest-annotations", "version": 1, "exportedAt": int(time.time() * 1000),
            "book": {"title": title, "author": author, "hash": partial_md5(epub.read_bytes()), "format": "EPUB"},
            "annotations": entries,
        }
        annotations.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    stats.update(pages=len(doc), chapters=len(chapters), images=len(images), wrong=check(epub, entries))
    return epub, annotations, stats


def page_list(numbers):
    return ", ".join(str(n) for n in sorted(set(numbers)))


def report(epub, annotations, stats):
    print(f"{epub}\n  {stats['pages']} pages, {stats['chapters']} chapters, {stats['images']} images; "
          f"{stats['furniture']} header, footer and page number lines left out")
    if stats["drawings"]:
        print(f"  Drawings made of lines (charts, tables' rules) are not carried over. "
              f"Compare with the PDF: pages {page_list(stats['drawings'])}")
    if stats["rotated"]:
        print(f"  {stats['rotated']} lines of sideways text left out")
    if annotations:
        print(annotations)
    if stats["total"]:
        print(f"  {stats['moved']} of {stats['total']} highlights and bookmarks moved")
    else:
        print("  No highlights to move")
    if stats["approximate"]:
        print(f"  Text differed a little, check these: pages {page_list(stats['approximate'])}")
    if stats["ambiguous"]:
        print(f"  Text is on the page more than once and the place is a guess, check these: pages {page_list(stats['ambiguous'])}")
    if stats["lost"]:
        print("  NOT found: pages " + page_list(n + 1 if n is not None else 0 for n, _ in stats["lost"]))
    if stats["unsupported"]:
        print(f"  {stats['unsupported']} drawings or free notes can't be moved")
    if stats["wrong"]:
        print(f"  CHECK FAILED: {stats['wrong']} addresses don't lead to their text")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("pdf", nargs="?", help="a PDF file; leave out to take one from the Readest library")
    parser.add_argument("--title", help="the book to take from the library, or with a PDF file, its title")
    parser.add_argument("--hash", help="the book's Readest id, when several share a title")
    parser.add_argument("--library", help="Readest's data folder or a backup zip (default: this machine's)")
    parser.add_argument("--annotations", help="with a PDF file: its Readest annotations export or config.json")
    parser.add_argument("--author")
    parser.add_argument("--language", help="language code, such as en or hu")
    parser.add_argument("-o", "--out", default=".", help="folder for the results (default: here)")
    args = parser.parse_args(argv)
    try:
        import pymupdf  # noqa: F401
    except ImportError:
        print("Needs PyMuPDF: pip install -r requirements-pdf.txt (on an Intel Mac: pip install pymupdf==1.28.2)",
              file=sys.stderr)
        return 1

    try:
        title, author, language, ink = args.title, args.author, args.language, False
        if args.pdf:
            data, notes = Path(args.pdf).expanduser().read_bytes(), []
            title = title or Path(args.pdf).stem
            if args.annotations:
                raw = json.loads(Path(args.annotations).expanduser().read_text(encoding="utf-8"))
                notes = raw.get("annotations") or raw.get("booknotes") or []
        elif args.title or args.hash:
            library = Library(args.library) if args.library else Library.find()
            book = library.book_by_hash(args.hash) if args.hash else library.find_book(args.title)
            data = library.pdf_bytes(book)
            notes, ink = library.notes(book)
            title, author = book.get("title"), author or book.get("author")
            language = language or book.get("primaryLanguage")
        else:
            parser.error("give a PDF file, or --title to take a book from the Readest library")
        epub, annotations, stats = convert(data, args.out, title, author, language, notes)
    except (ConversionError, OSError, json.JSONDecodeError) as error:
        print(error, file=sys.stderr)
        return 1
    report(epub, annotations, stats)
    if ink:
        print("  The book has handwriting, which stays with the PDF")
    # 2: the EPUB is there, but not every highlight is
    return 2 if stats["lost"] or stats["wrong"] else 0


if __name__ == "__main__":
    sys.exit(main())
