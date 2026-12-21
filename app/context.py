"""The text around a highlight.

tools/extract_context.py stores the text of every highlighted book in CONTEXT_DB,
one row per file in the book (a "section", which is a spine item). The app only
reads it. A highlight is located by searching for its text, so highlights without
a position (imported ones) work too. The Calibre position, when there is one, only
says where to look first and which of several matches is meant.

No app or Flask imports at module level: the extraction tool uses this module too.
"""
import bisect
import json
import re
import unicodedata
import zlib

# Bump when extraction changes, so unchanged books are extracted again.
EXTRACTOR_VERSION = 1

SCHEMA = """
CREATE TABLE IF NOT EXISTS books (
    book_id INTEGER NOT NULL,
    format TEXT NOT NULL,
    source_size INTEGER NOT NULL,
    source_mtime REAL NOT NULL,
    version INTEGER NOT NULL,
    PRIMARY KEY (book_id, format)
);
CREATE TABLE IF NOT EXISTS sections (
    book_id INTEGER NOT NULL,
    format TEXT NOT NULL,
    spine_index INTEGER NOT NULL,
    blocks BLOB NOT NULL,
    PRIMARY KEY (book_id, format, spine_index)
);
"""

# A block is [cfi_path, is_heading, text]: one paragraph, heading, list item...

CONTEXT_CHARS = 700  # Text shown on each side of the highlight.
MORE_CHARS = 2500    # Added per "show more".
MAX_MORE = 10

# Below this many characters a passage is only trusted where the position points,
# or when it occurs once in the whole book.
SHORT_PASSAGE = 12
ANCHOR = 32          # Characters matched at each end when the whole passage doesn't match.

_TRANSLATE = str.maketrans({
    "\u00ad": None, "\u200b": None, "\u200c": None, "\u200d": None, "\u2060": None, "\ufeff": None,
    "\u2018": "'", "\u2019": "'", "\u201a": "'", "\u201b": "'",
    "\u201c": '"', "\u201d": '"', "\u201e": '"', "\u201f": '"',
    "\u2010": "-", "\u2011": "-", "\u2012": "-", "\u2013": "-", "\u2014": "-", "\u2015": "-",
    "\u2212": "-",
})


def pack_blocks(blocks):
    return zlib.compress(json.dumps(blocks, ensure_ascii=False, separators=(",", ":")).encode(), 9)


def unpack_blocks(blob):
    return json.loads(zlib.decompress(blob))


def _normalize_token(token):
    token = token.translate(_TRANSLATE)
    if not token.isascii():
        token = unicodedata.normalize("NFKC", token).translate(_TRANSLATE)
    return token.casefold()


def normalize(text):
    """The form text is compared in: no whitespace, one case, plain quotes and dashes."""
    return "".join(_normalize_token(token) for token in text.split())


class _Section:
    """One section's normalized text, with a way back to (block, offset in block)."""

    def __init__(self, blocks):
        self.blocks = blocks
        parts, self.starts, self.refs = [], [], []
        position = 0
        for index, (_, _, text) in enumerate(blocks):
            for match in re.finditer(r"\S+", text):
                token = _normalize_token(match.group())
                if not token:
                    continue
                parts.append(token)
                self.starts.append(position)
                self.refs.append((index, match.start(), match.group()))
                position += len(token)
        self.text = "".join(parts)

    def source(self, position):
        """(block index, offset) of the character behind normalized position `position`."""
        i = bisect.bisect_right(self.starts, position) - 1
        index, offset, token = self.refs[i]
        wanted = position - self.starts[i]
        seen = 0
        for k, char in enumerate(token):
            seen += len(_normalize_token(char))
            if seen > wanted:
                return index, offset + k
        return index, offset + len(token) - 1

    def occurrences(self, needle, limit=50):
        found, start = [], self.text.find(needle)
        while start != -1 and len(found) < limit:
            found.append(start)
            start = self.text.find(needle, start + 1)
        return found


def _steps(cfi):
    """'/2/4[body]/10/1:35' -> [2, 4, 10, 1]."""
    path = re.sub(r"\[[^\]]*\]", "", cfi or "").split(":")[0]
    return [int(step) for step in re.findall(r"/(\d+)", path)]


def position_key(spine_index, start_cfi):
    """Sort key for where a highlight starts in its book: by section, then by the
    place inside it. The numbers in a CFI are compared as numbers."""
    offset = re.search(r":(\d+)", re.sub(r"\[[^\]]*\]", "", start_cfi))
    return (spine_index, _steps(start_cfi), int(offset.group(1)) if offset else 0)


def _closeness(section, start, wanted):
    """Sort key: how near the block holding `start` is to the CFI steps `wanted`."""
    path = _steps(section.blocks[section.source(start)[0]][0])
    common = 0
    for a, b in zip(path, wanted):
        if a != b:
            break
        common += 1
    gap = abs(path[common] - wanted[common]) if common < min(len(path), len(wanted)) else 0
    return (common, -gap)


def _approximate(section, needle):
    """(start, end) from matching just the ends of the passage, or None."""
    if len(needle) < ANCHOR:
        return None
    head, tail = needle[:ANCHOR], needle[-ANCHOR:]
    start = section.text.find(head)
    if start != -1:
        end = section.text.find(tail, start)
        if end != -1 and end + ANCHOR - start <= len(needle) * 1.5 + 200:
            return start, end + ANCHOR
        return start, min(start + len(needle), len(section.text))
    end = section.text.find(tail)
    if end != -1:
        return max(end + ANCHOR - len(needle), 0), end + ANCHOR
    return None


class Book:
    """A book's sections, each indexed for searching the first time it is needed."""

    def __init__(self, sections):
        # [(spine_index, blocks)], where blocks may still be packed, so that a lookup
        # only unpacks the sections it searches.
        self.sections = sections
        self._indexed = {}

    def __len__(self):
        return len(self.sections)

    def indexed(self, number, blocks):
        if number not in self._indexed:
            if isinstance(blocks, bytes):
                blocks = unpack_blocks(blocks)
            self._indexed[number] = _Section(blocks)
        return self._indexed[number]


def locate(book, passage, spine_index=None, start_cfi=None):
    """Find `passage` in `book`, a Book or a list of (spine_index, blocks).

    Returns None, or {"spine_index", "blocks", "start": (block, offset),
    "end": (block, offset), "exact": bool}. `end` points at the last character.
    """
    needle = normalize(passage or "")
    if not needle:
        return None

    def result(number, section, start, end, exact):
        return {
            "spine_index": number,
            "blocks": section.blocks,
            "start": section.source(start),
            "end": section.source(end - 1),
            "exact": exact,
        }

    if not isinstance(book, Book):
        book = Book(book)
    sections = book.sections
    # The section the position names goes first, then the rest, nearest first.
    if spine_index is not None:
        sections = sorted(sections, key=lambda item: abs(item[0] - spine_index))

    built, short_matches = [], []
    for number, blocks in sections:
        section = book.indexed(number, blocks)
        built.append((number, section))
        starts = section.occurrences(needle)
        if not starts:
            continue
        if number == spine_index:
            wanted = _steps(start_cfi)
            best = max(starts, key=lambda s: _closeness(section, s, wanted))
            return result(number, section, best, best + len(needle), True)
        if len(needle) >= SHORT_PASSAGE:
            return result(number, section, starts[0], starts[0] + len(needle), True)
        short_matches.extend((number, section, start) for start in starts)

    if len(short_matches) == 1:
        number, section, start = short_matches[0]
        return result(number, section, start, start + len(needle), True)

    for number, section in built:
        span = _approximate(section, needle)
        if span:
            return result(number, section, *span, False)
    return None


def excerpt(found, radius=CONTEXT_CHARS):
    """The blocks around a located passage, split into marked and unmarked segments.

    Returns (paragraphs, has_before, has_after). A paragraph is
    {"heading": bool, "segments": [(text, is_marked), ...]}.
    """
    blocks = found["blocks"]
    (first, first_offset), (last, last_offset) = found["start"], found["end"]

    def cut_before(text, budget):
        # Keep the end of `text`, starting at a word boundary.
        if len(text) <= budget:
            return text
        tail = text[len(text) - budget:]
        return "… " + (tail.split(None, 1)[1] if len(tail.split(None, 1)) > 1 else tail)

    def cut_after(text, budget):
        if len(text) <= budget:
            return text
        head = text[:budget]
        return (head.rsplit(None, 1)[0] if len(head.split()) > 1 else head) + " …"

    opening = blocks[first][2][:first_offset]
    budget = radius - len(opening)
    opening = cut_before(opening, radius)
    before = []
    index = first - 1
    while index >= 0 and budget > 0:
        text = blocks[index][2]
        before.append((index, cut_before(text, budget)))
        budget -= len(text)
        index -= 1
    has_before = index >= 0 or budget < 0 or opening != blocks[first][2][:first_offset]

    closing = blocks[last][2][last_offset + 1:]
    budget = radius - len(closing)
    closing_cut = cut_after(closing, radius)
    after = []
    index = last + 1
    while index < len(blocks) and budget > 0:
        text = blocks[index][2]
        after.append((index, cut_after(text, budget)))
        budget -= len(text)
        index += 1
    has_after = index < len(blocks) or budget < 0 or closing_cut != closing

    paragraphs = [_paragraph(blocks[i], [(text, False)]) for i, text in reversed(before)]
    for i in range(first, last + 1):
        text = blocks[i][2]
        start = first_offset if i == first else 0
        end = last_offset + 1 if i == last else len(text)
        segments = [
            (opening if i == first else "", False),
            (text[start:end], True),
            (closing_cut if i == last else "", False),
        ]
        paragraphs.append(_paragraph(blocks[i], segments))
    paragraphs += [_paragraph(blocks[i], [(text, False)]) for i, text in after]
    return paragraphs, has_before, has_after


def _paragraph(block, segments):
    return {"heading": bool(block[1]), "segments": [s for s in segments if s[0]]}


def stored_books(conn):
    return {(book_id, fmt) for book_id, fmt in conn.execute("SELECT book_id, format FROM books")}


def load_sections(conn, book_id, fmt):
    """[(spine_index, packed blocks)] for a book, preferring the highlight's own format."""
    formats = [row[0] for row in conn.execute("SELECT format FROM books WHERE book_id = ?", (book_id,))]
    if not formats:
        return []
    chosen = fmt if fmt in formats else sorted(formats, key=lambda f: f != "EPUB")[0]
    rows = conn.execute(
        "SELECT spine_index, blocks FROM sections WHERE book_id = ? AND format = ?"
        " ORDER BY spine_index",
        (book_id, chosen),
    )
    return list(rows)
