# Data and state

Where each kind of data lives, and the rules that follow from it.

- **Freeform highlights live in `FREEFORM_DB`** (`app/freeform.py`), a second SQLite file the app does write. The temp views union it in, and each collection appears as a book with a negative id (`b.kind` is `book` or `other`), so ordinary queries include it without extra code. Book routes use `<int(signed=True):book_id>`. Titles differing only in capitals are one collection; accents make another.
- **Deleting a highlight moves it to the trash**: a freeform one gets `deleted_at`, a Calibre one a `calibre_trash` row in `FREEFORM_DB`. The views leave both out (and a collection with nothing else in it), so no query has to; `get_trash_items` reads them back. State entries stay until deletion for good (`/trash`), the only thing that calls `forget_state`. A Calibre highlight deleted for good keeps its row with `purged = 1`, and `tools/delete_from_calibre.py`, run by `deploy.sh` before it copies `metadata.db`, deletes it from the library.
- **Notes written in Capsule live in `FREEFORM_DB` too** (`note_edits`, keyed by `annot_id`, each with `base`, Calibre's note at the time). The view shows Capsule's while Calibre's still equals `base` or is empty. Once Calibre's changes to something else, `notes` is Calibre's and `capsule_note` holds Capsule's. A freeform highlight's note is just its own `notes` column. `/note/<id>` returns the card's notes (`note_block`) so the page changes in place.
- **User state lives outside the DB**, in a JSON file keyed by highlight id (Calibre's `annot_id`, or `ff-…` for a freeform one): `{"<id>": {"favorite": bool, "archived": bool, "last_read": float|null, "read_count": int, "interval_days": int, "history": [float], "previous": {…}, "place": float, "tags": [str]}}`. Any field may be missing from an entry; read `read_count` and `interval_days` through `read_count(state, id)` and `read_interval(state, id)`, which fill in defaults. `history` is every read time since the log was added (the stats page's streak and calendar count it); `previous` holds what the latest mark overwrote, for undo. Only `update_last_read` and `undo_last_read` write these. `place` is when focused view last stepped to the highlight (`save_place`). Path comes from `HIGHLIGHTS_STATE_FILE`.
- **Settings the owner changes in the app are in `SETTINGS_FILE`**, a JSON file; `utils.SETTINGS` names them; defaults and ranges are in `NUMBER_SETTINGS`, `CHOICE_SETTINGS` and `TEXT_SETTINGS` beside it. Read one with `read_setting` (`setting()` in templates), which falls back to the default. Settings from env vars (`config.py`) are for whoever deploys.
- **An export (`/export`) leaves nothing out on purpose**: everything, or one book or tag with `?book_id=` / `?tag=`. What it includes is in [highlights §Export](../../product/description/highlights.md#export).
- **A highlight may have no position** (`spine_index` / `start_cfi` are NULL for imported and freeform ones). Don't build a viewer link for those.
- **Calibre links** use the `calibre://view-book/...` scheme. They only work on a machine with Calibre installed.

## Related

- [Database standard](../standards/database.md)
- [Configuration](configuration.md)
