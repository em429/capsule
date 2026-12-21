#!/usr/bin/env python3
"""One-time import of a Readwise CSV export. Uses only the standard library.

    1. python3 tools/import_readwise.py match --library ~/"Calibre Library"
       Asks, for every title in the export, which Calibre book it is. Answers are
       saved after each one, so you can quit and resume.
    2. python3 tools/import_readwise.py apply --library ~/"Calibre Library"
       Shows what would be imported. Nothing is written.
    3. The same with --write (close Calibre first).

Matched books get their highlights in the Calibre library. Everything else, and
which highlights are favorites, goes to a seed file that `python3 -m app.seed` loads.
"""
import argparse
import csv
import functools
import hashlib
import json
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import unicodedata
from contextlib import closing
from datetime import datetime, timezone
from difflib import SequenceMatcher
from pathlib import Path

CSV_PATH = "data/readwise-data.csv"
MATCHES_PATH = "data/readwise_matches.json"
SEED_PATH = "data/readwise_seed.json"
CALIBRE_DEBUG = "/Applications/calibre.app/Contents/MacOS/calibre-debug"
STRONG_SCORE = 0.9   # Enter accepts the first suggestion at or above this.
MIN_SCORE = 0.45     # Weaker candidates are not suggested.
MIN_OVERLAP = 40     # Shorter shared passages don't make two highlights near-duplicates.

# The owner's choices. Prospero and stock or options trading are not imported:
EXCLUDED_DOCUMENT_TAGS = {"prospero", "trading"}
EXCLUDED_NAMES = re.compile(r"prospero|kailas|trading|trader|stock market|\boptions\b", re.I)  # title or author
# These go straight to an "other item" category, without being asked about. The first part is
# looked for in the title or author, ignoring case, accents, spaces and punctuation.
AUTOMATIC_CATEGORIES = (
    ("lindynewsletter", "Lindy Newsletter"),
    ("paulskallas", "Lindy Newsletter"),
    ("kiszamolo", "Kiszamolo"),
    ("simonwillison", "Simon Willison"),
    ("readertwitterlist", "Twitter"),
    ("readwise", "Readwise"),
    ("readerpublicbeta", "Readwise"),
    ("davidheinemeierhansson", "DHH"),
    ("moretothat", "More To That"),
)


# Reading the export

def _tags(value):
    return {tag.strip().casefold() for tag in (value or "").split(",") if tag.strip()}


def _added_by_readwise(row):
    """A "supplemental" highlight: one popular with other readers, which Readwise adds to a
    book in batches of ten. The CSV has no source column. In the owner's export these are
    exactly the rows with an Amazon Book ID and an "order" location (blank for the first of
    a batch). Highlights synced from a Kindle have a "location" one instead."""
    return bool(row["Amazon Book ID"].strip()) and row["Location Type"].strip() in ("order", "")


def _is_excluded(row):
    """About Prospero or trading. A tag on a single highlight doesn't count, so one tagged
    passage in a history book stays."""
    return bool(_tags(row["Document tags"]) & EXCLUDED_DOCUMENT_TAGS
                or EXCLUDED_NAMES.search(f"{row['Book Title']} {row['Book Author']}"))


def automatic_answer(title, author):
    """The match for a title that is filed without asking, or None."""
    name = _plain(f"{title} {author}").replace(" ", "")
    for marker, category in AUTOMATIC_CATEGORIES:
        if marker in name:
            return {"to": "freeform", "kind": "other", "title": category}
    return None


def read_export(path):
    """{(title, author): [highlight, ...]}, without discarded or empty highlights, and without
    the popular ones Readwise added unless you favorited one or wrote a note on it.
    Prospero and trading are left out altogether."""
    books, added, excluded = {}, 0, 0
    with open(path, encoding="utf-8-sig", newline="") as f:
        for row in csv.DictReader(f):
            text = row["Highlight"].strip()
            tags = _tags(row["Tags"])
            notes = row["Note"].strip()
            if _added_by_readwise(row) and not ("favorite" in tags or notes):
                added += 1
                continue
            if not text or "discard" in tags:
                continue
            if _is_excluded(row):
                excluded += 1
                continue
            title = row["Book Title"].strip() or "Untitled"
            author = row["Book Author"].strip()
            when = row["Highlighted at"].strip()
            moment = datetime.fromisoformat(when) if when else datetime(2000, 1, 1, tzinfo=timezone.utc)
            digest = hashlib.sha1("\x1f".join((title, author, when, text)).encode()).hexdigest()[:20]
            books.setdefault((title, author), []).append({
                "hash": digest,
                "text": text,
                "notes": notes,
                "moment": moment,
                "asin": row["Amazon Book ID"].strip(),
                "favorite": "favorite" in tags,
            })
    if added:
        print(f"Left out {added} popular highlights that Readwise added (none favorited or with a note).")
    if excluded:
        print(f"Left out {excluded} highlights about Prospero or trading.")
    return books


def book_key(title, author):
    return f"{title}\x1f{author}"


# Reading the Calibre library

def library_db(library):
    path = Path(library).expanduser()
    return path if path.name == "metadata.db" else path / "metadata.db"


def _open_read_only(path):
    if not path.is_file():
        sys.exit(f"No Calibre database at {path}")
    return closing(sqlite3.connect(f"{path.resolve().as_uri()}?mode=ro", uri=True))


def read_library(library):
    """{book_id: {title, authors, asins, formats}}"""
    books = {}
    with _open_read_only(library_db(library)) as conn:
        for book_id, title in conn.execute("SELECT id, title FROM books"):
            books[book_id] = {"title": title, "authors": [], "asins": set(), "formats": []}
        for book_id, name in conn.execute(
            "SELECT l.book, a.name FROM books_authors_link l JOIN authors a ON a.id = l.author"
        ):
            books[book_id]["authors"].append(name)
        for book_id, value in conn.execute(
            "SELECT book, val FROM identifiers WHERE type IN ('amazon', 'mobi-asin', 'asin')"
        ):
            books[book_id]["asins"].add(value.upper())
        for book_id, fmt in conn.execute("SELECT book, format FROM data"):
            books[book_id]["formats"].append(fmt.upper())
    return books


# Matching

def _plain(text):
    text = unicodedata.normalize("NFKD", text).casefold()
    return " ".join(re.findall(r"\w+", "".join(c for c in text if not unicodedata.combining(c))))


def _main_title(title):
    return _plain(re.split(r"[:(\[]| - ", title)[0]) or _plain(title)


def candidates(title, author, asins, library, limit=5):
    """[(score, book_id)], best first. 1.0 means the ASIN matches."""
    full, short = _plain(title), _main_title(title)
    author_words = set(_plain(author).split())
    scored = []
    for book_id, book in library.items():
        if asins & book["asins"]:
            scored.append((1.0, book_id))
            continue
        score = SequenceMatcher(None, full, _plain(book["title"])).ratio()
        if short == _main_title(book["title"]):
            score = max(score, 0.88)
        else:
            score = max(score, 0.9 * SequenceMatcher(None, short, _main_title(book["title"])).ratio())
        if author_words & set(_plain(" ".join(book["authors"])).split()):
            score += 0.08
        elif author_words and book["authors"]:
            score -= 0.08
        if score >= MIN_SCORE:
            scored.append((min(score, 0.99), book_id))
    scored.sort(key=lambda item: (-item[0], item[1]))
    return scored[:limit]


def _load_json(path, default):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except FileNotFoundError:
        return default


def _save_json(path, data):
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    with open(path + ".tmp", "w", encoding="utf-8") as f:
        json.dump(data, f, indent=1, ensure_ascii=False)
    os.replace(path + ".tmp", path)


def _describe(book):
    return f"{book['title']} / {', '.join(book['authors'])} [{', '.join(book['formats']) or 'no file'}]"


def ask(title, author, highlights, library, position):
    """One manual decision. Returns the match to store, or None to quit."""
    shown = candidates(title, author, {h["asin"].upper() for h in highlights if h["asin"]}, library)
    print(f"\n{position}  {title} / {author or 'unknown'}  ({len(highlights)} highlights)")
    print(f"    first highlight: {highlights[0]['text'][:120]!r}")
    while True:
        for number, (score, book_id) in enumerate(shown, start=1):
            print(f"  {number}. {_describe(library[book_id])}  ({score:.2f}, id {book_id})")
        strong = bool(shown) and shown[0][0] >= STRONG_SCORE
        print(f"  number = that book{' (Enter = 1)' if strong else ''}, /words = search Calibre,")
        print("  f = book not in Calibre, o = other item, k = skip, q = save and quit")
        answer = input("> ").strip()
        if not answer and strong:
            return {"to": "calibre", "book_id": shown[0][1]}
        if answer.isdigit() and 1 <= int(answer) <= len(shown):
            return {"to": "calibre", "book_id": shown[int(answer) - 1][1]}
        if answer.startswith("/"):
            words = _plain(answer[1:]).split()
            found = [
                book_id for book_id, book in library.items()
                if all(w in _plain(f"{book['title']} {' '.join(book['authors'])}") for w in words)
            ]
            shown = [(0.0, book_id) for book_id in found[:15]]
            if not found:
                print("  nothing found")
        elif answer in ("f", "o"):
            label = "Title" if answer == "f" else "Category"
            name = input(f"  {label} [{title}]: ").strip() or title
            return {"to": "freeform", "kind": "book" if answer == "f" else "other", "title": name}
        elif answer == "k":
            return {"to": "skip"}
        elif answer == "q":
            return None


def match(args):
    export = read_export(args.csv)
    library = read_library(args.library)
    matches = _load_json(args.matches, {})
    asked = [key for key in export if not automatic_answer(*key)]
    pending = [key for key in asked if book_key(*key) not in matches]
    pending.sort(key=lambda key: -len(export[key]))
    print(f"{len(export)} titles in the export: {len(export) - len(asked)} filed automatically,"
          f" {len(asked) - len(pending)} already answered.")
    for number, (title, author) in enumerate(pending, start=1):
        try:
            answer = ask(title, author, export[(title, author)], library, f"[{number}/{len(pending)}]")
        except (EOFError, KeyboardInterrupt):
            answer = None
        if answer is None:
            print("\nSaved. Run match again to continue.")
            return
        matches[book_key(title, author)] = answer
        _save_json(args.matches, matches)
    print(f"\nAll titles answered. Next: apply (answers are in {args.matches}).")


# Importing

def _existing(library):
    """{book_id: [(annot_id, normalized text, has a note)]} for highlights made in Calibre.
    Ones this tool imported earlier are left out, so a rerun decides the same way."""
    existing = {}
    with _open_read_only(library_db(library)) as conn:
        for book_id, annot_id, text, notes in conn.execute(
            "SELECT book, annot_id, JSON_EXTRACT(annot_data, '$.highlighted_text'),"
            " JSON_EXTRACT(annot_data, '$.notes') FROM annotations"
            " WHERE annot_type = 'highlight' AND user != 'readwise'"
        ):
            if text:
                # A note of only blank space or dots says nothing: it counts as none.
                has_note = bool((notes or "").strip(" \t\r\n."))
                existing.setdefault(book_id, []).append((annot_id, _plain(text), has_note))
    return existing


@functools.lru_cache(maxsize=None)
def _runs(text, length):
    return frozenset(text[i:i + length] for i in range(len(text) - length + 1))


def shared_length(first, second):
    """How much of two normalized highlights is the same passage, or 0 if they are not
    near-duplicates: identical, one containing the other, or at least half of the
    shorter one shared."""
    if first == second:
        return len(first)
    short, long = sorted((first, second), key=len)
    if len(short) < MIN_OVERLAP:
        return 0
    if short in long:
        return len(short)
    # Only runs of `run` characters or more count. Comparing character by character is slow,
    # so first bound what they could add up to: most pairs share no such run at all.
    run, need = MIN_OVERLAP // 2, max(MIN_OVERLAP, len(short) / 2)
    runs = _runs(long, run)
    covered = end = 0
    for i in range(len(short) - run + 1):
        if short[i:i + run] in runs:
            covered += i + run - max(i, end)
            end = i + run
    if covered < need:
        return 0
    blocks = SequenceMatcher(None, short, long, autojunk=False).get_matching_blocks()
    shared = sum(block.size for block in blocks if block.size >= run)
    return shared if shared >= need else 0


def build_plan(export, library, existing, matches):
    """Decide where every highlight goes. Writes nothing."""
    per_book, freeform, favorites, notes = {}, [], [], {}
    counts = dict.fromkeys(("calibre", "freeform", "duplicate", "skipped", "unanswered"), 0)

    for (title, author), highlights in export.items():
        # The automatic rule wins over an answer saved before it existed.
        answer = automatic_answer(title, author) or matches.get(book_key(title, author))
        if answer is None or answer["to"] == "skip":
            counts["skipped" if answer else "unanswered"] += len(highlights)
            continue
        for h in highlights:
            if answer["to"] == "freeform":
                new_id = f"ff-rw-{h['hash']}"
                # An article filed under a category keeps its own title, shown on tap.
                own_title = answer["kind"] == "other" and answer["title"] != title
                freeform.append({
                    "id": new_id, "kind": answer["kind"], "title": answer["title"],
                    "source": title if own_title else None,
                    "text": h["text"], "notes": h["notes"] or None,
                    "timestamp": h["moment"].timestamp(),
                })
                counts["freeform"] += 1
            else:
                book_id = answer["book_id"]
                if book_id not in library:
                    sys.exit(f"{title!r} is matched to book {book_id}, which is not in this library.")
                text = _plain(h["text"])
                # Calibre's copy wins over a near-duplicate from Readwise.
                length, same, has_note = max(
                    ((shared_length(text, other), annot_id, noted)
                     for annot_id, other, noted in existing.get(book_id, [])),
                    default=(0, None, False),
                )
                if length:
                    counts["duplicate"] += 1
                    if h["favorite"]:
                        favorites.append(same)
                    if h["notes"] and not has_note:  # and it hands over its note
                        earlier = notes.get(same, (title, ""))[1]
                        if h["notes"] not in earlier:
                            notes[same] = (title, f"{earlier}\n\n{h['notes']}".strip())
                    continue
                new_id = f"readwise-{h['hash']}"
                annotation = {
                    "type": "highlight", "uuid": new_id, "highlighted_text": h["text"],
                    "timestamp": h["moment"].astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ"),
                }
                if h["notes"]:
                    annotation["notes"] = h["notes"]
                per_book.setdefault(book_id, []).append(annotation)
                counts["calibre"] += 1
            if h["favorite"]:
                favorites.append(new_id)

    books = []
    for book_id, annotations in sorted(per_book.items()):
        formats = library[book_id]["formats"]
        fmt = "EPUB" if "EPUB" in formats or not formats else formats[0]
        books.append({"book_id": book_id, "format": fmt, "annotations": annotations})
    return {
        "books": books,
        "seed": {"freeform": freeform, "favorites": sorted(set(favorites))},
        "counts": counts,
        "notes": notes,  # {annot_id: (title, note)} for Calibre highlights that have none
    }


def _calibre_is_running():
    if not shutil.which("pgrep"):
        return False
    return subprocess.run(["pgrep", "-x", "calibre|ebook-viewer|calibre-server"],
                          stdout=subprocess.DEVNULL).returncode == 0


def write_to_calibre(library, books, notes, calibre_debug, backup_dir):
    """Back up metadata.db, then add the highlights and notes through calibre-debug."""
    database = library_db(library).resolve()
    os.makedirs(backup_dir, exist_ok=True)
    backup = os.path.join(backup_dir, f"metadata.before-readwise-{datetime.now():%Y%m%d-%H%M%S}.db")
    with _open_read_only(database) as source, closing(sqlite3.connect(backup)) as target:
        source.backup(target)
    print(f"Backed up metadata.db to {backup}")

    script = Path(__file__).with_name("calibre_write.py").resolve()
    with tempfile.TemporaryDirectory() as tmp:
        plan_path = os.path.join(tmp, "plan.json")
        _save_json(plan_path, {"library": str(database.parent), "books": books, "notes": notes})
        subprocess.run([calibre_debug, "-e", str(script), "--", plan_path], check=True)


def apply(args):
    export = read_export(args.csv)
    library = read_library(args.library)
    matches = _load_json(args.matches, None)
    if matches is None:
        sys.exit(f"No answers at {args.matches}. Run match first.")
    plan = build_plan(export, library, _existing(args.library), matches)
    counts, seed = plan["counts"], plan["seed"]
    print(f"{counts['calibre']} highlights into Calibre, across {len(plan['books'])} books")
    print(f"{counts['freeform']} highlights into freeform")
    print(f"{len(seed['favorites'])} favorites")
    print(f"{counts['duplicate']} left out as near-duplicates of Calibre highlights, {counts['skipped']} skipped by you,"
          f" {counts['unanswered']} not answered yet")

    notes = {annot_id: note for annot_id, (_, note) in plan["notes"].items()}
    if notes:
        print(f"\n{len(notes)} Calibre highlights without a note get the one from their near-duplicate:")
        for title, note in plan["notes"].values():
            print(f"  {title}: {note}")

    if not args.write:
        print("\nDry run: nothing was written. Add --write to import.")
        return
    if _calibre_is_running():
        sys.exit("Calibre is running. Close it (and its viewer) first.")
    if plan["books"] or notes:
        write_to_calibre(args.library, plan["books"], notes, args.calibre_debug,
                         os.path.dirname(os.path.abspath(args.seed)))
    _save_json(args.seed, seed)
    print(f"Wrote {args.seed}. Load it with: python3 -m app.seed {args.seed}")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("command", choices=("match", "apply"))
    parser.add_argument("--library", required=True, help="Calibre library folder (or its metadata.db)")
    parser.add_argument("--csv", default=CSV_PATH)
    parser.add_argument("--matches", default=MATCHES_PATH)
    parser.add_argument("--seed", default=SEED_PATH)
    parser.add_argument("--write", action="store_true", help="apply: actually import")
    parser.add_argument("--calibre-debug", default=shutil.which("calibre-debug") or CALIBRE_DEBUG)
    args = parser.parse_args(argv)
    {"match": match, "apply": apply}[args.command](args)


if __name__ == "__main__":
    main()
