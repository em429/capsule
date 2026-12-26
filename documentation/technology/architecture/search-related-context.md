# Search, related highlights and context

- **Book text for the context view lives in `CONTEXT_DB`**, built from the library by `tools/extract_context.py` and uploaded by `deploy.sh`. The app can't read book files. Highlights are located by their text; `spine_index` / `start_cfi` only say where to look first, and choose among several matches there. Bump `EXTRACTOR_VERSION` when extraction changes.
- **Related highlights are matched by meaning, ahead of time.** The server runs no model: `deploy.sh` runs `tools/embed_related.py` on the snapshot and uploads each highlight's nearest others (`RELATED_DB`). A highlight the file doesn't cover, or whose text has changed since, falls back to shared words. Archived, vocabulary, favorites only and one-per-book are applied at request time, so the file holds many more neighbours than are shown. Change the model and its checksums together; vectors are cached per model.
- **The related-words index and search's folded text are cached in memory** (`models.db.LibraryCache`), per process, because working them out is too slow per page view. Each is rebuilt when `DB_PATH` or `FREEFORM_DB` changes on disk (time or size): by the thread `BACKGROUND_INDEX=1` starts, or else by the request that needs it. Neither holds anything from the state file; archiving is applied per request. Folded text is keyed by the original text, so it can't give a stale answer.

## Extracting book text

The app can't read your book files, so their text is extracted first, on the machine that has the library:

```bash
venv/bin/python -m tools.extract_context --library ~/"Calibre Library"
```

`deploy.sh` runs this for you and uploads the result, so on Fly there is nothing extra to do. Run it by hand for local use.

- Only books with highlights are extracted, as plain text, into `data/context.db`. Books that haven't changed are skipped.
- EPUB is read directly. MOBI, AZW3 and PDF are converted with Calibre's `ebook-convert` first; PDF text can come out with odd line breaks or page headers. DRM-protected files can't be read, and the tool lists the books it failed on.
- The highlight is found by searching for its text, so imported highlights with no position work too. Freeform highlights have no book, so no context.
- A highlight you just made shows its context after the next deploy (or run).
- Add `--report` to count how many of your highlights are found.

## Setting up related highlights

Install it once:

```bash
venv/bin/pip install -r requirements-related.txt
```

`deploy.sh` then updates the matches and uploads `data/related.db`. The first run downloads the model (about 2.3 GB) and then works through every highlight, which can take most of an hour, so run `./deploy.sh` by hand that once. Later runs only work through new or edited highlights. Stopping it keeps the highlights already done. On an Intel Mac it needs Python 3.13 or older, or 3.12 or older on macOS 12 and earlier.

To run it without deploying:

```bash
venv/bin/python -m tools.embed_related --db ~/"Calibre Library/metadata.db"
```

## Related

- [User-facing behaviour](../../product/description/highlights.md)
