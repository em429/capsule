# Search, related highlights and context

- **Book text for the context view lives in `CONTEXT_DB`**, built from the library by `tools/extract_context.py` and uploaded by `deploy.sh`. The app can't read book files. Highlights are located by their text; `spine_index` / `start_cfi` only say where to look first. Bump `EXTRACTOR_VERSION` when extraction changes.
- **Related highlights are matched by meaning, ahead of time.** The server runs no model: `deploy.sh` runs `tools/embed_related.py` on the snapshot and uploads each highlight's nearest others (`RELATED_DB`). A highlight the file doesn't cover, or whose text has changed since, falls back to shared words. Archived, vocabulary, favorites only and one-per-book are applied at request time, so the file holds many more neighbours than are shown. Change the model and its checksums together; vectors are cached per model.
- **The related-words index and search's folded text are cached in memory** (`models.db.LibraryCache`), per process, because working them out is too slow per page view. Each is rebuilt when `DB_PATH` or `FREEFORM_DB` changes on disk (time or size): by the thread `BACKGROUND_INDEX=1` starts, or else by the request that needs it. Neither holds anything from the state file; archiving is applied per request. Folded text is keyed by the original text, so it can't give a stale answer.

## Related

- [User-facing behaviour](../../product/description/highlights.md)
