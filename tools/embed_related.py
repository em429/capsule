"""Find each highlight's closest others by meaning, for the related highlights.

    python3 -m tools.embed_related --db "/path/to/metadata.db"

Reads the library and the newest backup of freeform.db (writing to neither), turns every
highlight into a vector with a multilingual model that runs on this machine, and writes
data/related.db, which deploy.sh uploads. Vectors are kept in data/embeddings.db, so only
new or edited highlights go through the model again, and a run that changes nothing leaves
the output file as it was. The first run downloads the model (about 2.3 GB). Needs
requirements-related.txt; without it, says so and does nothing. Prints counts, never text.
"""
import argparse
import hashlib
import importlib.util
import os
import sqlite3
import sys
import urllib.request
from contextlib import closing
from pathlib import Path

from app import app, meaning
from app.models.db import fetch
from tools import backup

ROOT = Path(__file__).resolve().parent.parent
NEEDS = ("numpy", "onnxruntime", "tokenizers")

# The app drops other copies, archived highlights and all but one a book, and "favorites
# only" drops nearly all, so it needs many more than it shows.
NEIGHBOURS = 200

# Chosen for matching across languages: smaller models group passages by the language they
# are in before what they say.
MODEL = "BAAI/bge-m3"
REVISION = "5617a9f61b028005a4858fdac845db406aefb181"
MODEL_FILES = {  # Each with its SHA-256. model.onnx reads model.onnx_data from beside it.
    "onnx/model.onnx": "f84251230831afb359ab26d9fd37d5936d4d9bb5d1d5410e66442f630f24435b",
    "onnx/model.onnx_data": "1eebfb28493f67bba03ce0ef64bfdc7fc5a3bd9d7493f818bb1d78cd798416b4",
    "onnx/tokenizer.json": "6710678b12670bc442b99edc952c4d996ae309a7020c1fa0096dd245c2faf790",
}
# The model takes more, but highlights are short and a long one would take much longer.
MAX_TOKENS = 512


def read_highlights(db, freeform=None):
    """[(id, book id, text)] as the app sees them, one for each id, sorted by id."""
    saved = {key: app.config[key] for key in ("DB_PATH", "FREEFORM_DB")}
    app.config.update(DB_PATH=str(db), FREEFORM_DB=str(freeform or ""))
    try:
        with app.app_context():
            rows = fetch(
                """
                SELECT a.id, a.book, a.highlighted_text
                FROM all_annotations a
                JOIN all_books b ON a.book = b.id
                WHERE a.highlighted_text != '';
                """
            )
    finally:
        app.config.update(saved)
    return sorted({row["id"]: tuple(row) for row in rows}.values())


def fetch_model(folder, log=print):
    """Download whichever model files aren't in `folder`, checking each."""
    folder.mkdir(parents=True, exist_ok=True)
    for name, wanted in MODEL_FILES.items():
        target = folder / Path(name).name
        if target.exists():
            continue
        log(f"Downloading {MODEL} {name}")
        part = target.with_name(target.name + ".part")
        digest = hashlib.sha256()
        url = f"https://huggingface.co/{MODEL}/resolve/{REVISION}/{name}"
        with urllib.request.urlopen(url, timeout=60) as response, open(part, "wb") as out:
            while chunk := response.read(1 << 20):
                digest.update(chunk)
                out.write(chunk)
        if digest.hexdigest() != wanted:
            part.unlink()
            raise RuntimeError(f"{name} doesn't match its checksum")
        part.replace(target)


def load_model(folder):
    """A function from a text to its vector, of length 1."""
    import numpy as np
    import onnxruntime
    from tokenizers import Tokenizer

    tokenizer = Tokenizer.from_file(str(folder / "tokenizer.json"))
    session = onnxruntime.InferenceSession(str(folder / "model.onnx"), providers=["CPUExecutionProvider"])

    def embed(text):
        ids = tokenizer.encode(text).ids
        if len(ids) > MAX_TOKENS:
            ids = ids[:MAX_TOKENS - 1] + ids[-1:]  # Keeping the end marker.
        ids = np.array([ids], dtype=np.int64)
        feed = {"input_ids": ids, "attention_mask": np.ones_like(ids)}
        vector = session.run(["sentence_embedding"], feed)[0][0].astype(np.float32)
        return vector / np.linalg.norm(vector)

    return embed


def vectors(highlights, cache, make_embed, log=print):
    """A vector for each highlight, as rows of a matrix, and how many had to be made.
    `make_embed` is only called if some are missing."""
    import numpy as np

    with closing(sqlite3.connect(cache)) as conn:
        conn.execute("CREATE TABLE IF NOT EXISTS vectors"
                     " (model TEXT, text_hash TEXT, vector BLOB, PRIMARY KEY (model, text_hash))")
        model = f"{MODEL}@{REVISION}"
        stored = dict(conn.execute("SELECT text_hash, vector FROM vectors WHERE model = ?", (model,)))
        missing = {meaning.text_hash(text): text for _, _, text in highlights}
        missing = {key: text for key, text in missing.items() if key not in stored}
        embed = make_embed() if missing else None
        for count, (key, text) in enumerate(missing.items(), 1):
            stored[key] = np.asarray(embed(text), dtype=np.float32).tobytes()
            conn.execute("INSERT INTO vectors VALUES (?, ?, ?)", (model, key, stored[key]))
            if count % 200 == 0 or count == len(missing):
                conn.commit()  # Ctrl+C keeps what is already done.
                log(f"  {count}/{len(missing)} highlights")
    matrix = [np.frombuffer(stored[meaning.text_hash(text)], dtype=np.float32) for _, _, text in highlights]
    return np.array(matrix), len(missing)


def neighbour_rows(highlights, matrix, count=NEIGHBOURS):
    """The rows of the output file: for each highlight, the closest ones from other books."""
    import numpy as np

    books = np.array([book for _, book, _ in highlights])
    rows = []
    for start in range(0, len(highlights), 500):  # In blocks, to keep memory small.
        for n, scores in enumerate(matrix[start:start + 500] @ matrix.T, start):
            scores[books == books[n]] = -np.inf
            closest = np.argsort(-scores, kind="stable")[:count]
            closest = closest[scores[closest] > -np.inf]
            annotation_id, _, text = highlights[n]
            rows.append((n, annotation_id, meaning.text_hash(text), meaning.pack(closest.tolist())))
    return rows


def write(out, rows):
    """Put `rows` in `out`, leaving it alone if it already holds them. Says whether it wrote."""
    if out.exists():
        with closing(sqlite3.connect(out)) as conn:
            if conn.execute("SELECT n, id, text_hash, nearest FROM highlights ORDER BY n").fetchall() == rows:
                return False
    part = out.with_name(out.name + ".part")
    part.unlink(missing_ok=True)
    with closing(sqlite3.connect(part)) as conn, conn:
        conn.executescript(meaning.SCHEMA)
        conn.executemany("INSERT INTO highlights VALUES (?, ?, ?, ?)", rows)
    part.replace(out)
    return True


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--db", required=True, type=Path, help="the library's metadata.db, or a copy of it")
    parser.add_argument("--freeform", type=Path, help="default: the newest copy in data/backups")
    parser.add_argument("--out", type=Path, default=ROOT / "data" / "related.db")
    parser.add_argument("--cache", type=Path, default=ROOT / "data" / "embeddings.db")
    parser.add_argument("--model", type=Path, default=ROOT / "data" / "models" / MODEL.split("/")[1])
    args = parser.parse_args(argv)

    missing = [name for name in NEEDS if importlib.util.find_spec(name) is None]
    if missing:
        print(f"Related highlights by meaning: off, {', '.join(missing)} not installed. To turn them on:"
              " venv/bin/pip install -r requirements-related.txt")
        return 0
    if not args.db.is_file():
        print(f"No database at {args.db}", file=sys.stderr)
        return 1

    for path in (args.out, args.cache):
        os.makedirs(path.parent, exist_ok=True)
    freeform = args.freeform or backup.newest_copy(ROOT / "data" / "backups", "freeform.db")
    highlights = read_highlights(args.db, freeform)

    def make_embed():
        fetch_model(args.model)
        return load_model(args.model)

    matrix, made = vectors(highlights, args.cache, make_embed)
    wrote = bool(highlights) and write(args.out, neighbour_rows(highlights, matrix))
    print(f"Related highlights: {len(highlights)} highlights, {made} new or edited,"
          f" {args.out} {'written' if wrote else 'unchanged'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
