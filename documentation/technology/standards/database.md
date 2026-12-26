# Database Standard

> Established: 2026-12-26
> Applies to: `app/models/`, `app/freeform.py`, `tools/`

## Principle

The Calibre library is the owner's data and Capsule is only a reader of it. Every query goes through the same views and filters, so a highlight behaves the same everywhere.

## FORBIDDEN

| Forbidden | Use instead |
|---|---|
| Writing to `metadata.db` from the app | State file, or `FREEFORM_DB` |
| Identifying a highlight by `annotations.id` | `annot_id`, through the temp views |
| `LIKE` or `lower()` for text matching | `fold_text`, `fold()` in SQL |
| Filtering after a `LIMIT` | Pick ids, filter, then fetch |
| A highlight dict built in a listing's own query | `highlight_rows` and `to_annotation` |
| A listing or count without `NOT_ARCHIVED` | End the `WHERE` with `models.db.NOT_ARCHIVED` |
| Resurfacing or counting vocabulary words | Pass `not_resurfaced_ids_json(state)` |
| `load_state()` per row | Load once, pass the dict |

## Rules

- **The app never writes to the Calibre DB.** `get_db_connection()` opens it with `mode=ro`. The exception is `tools/delete_from_calibre.py`, run on the machine with the library and writing through Calibre's own API, which deletes highlights the owner deleted for good. Highlights under the annotation user `readwise` in the library came from a one-time import.
- **A highlight's id is Calibre's `annot_id`, never `annotations.id`.** Calibre re-inserts a book's rows when the viewer saves, so row ids change. The app's listings read the temp views from `models.db._create_views`, which expose `annot_id` as `id`. State keys starting `row:` are old row ids whose highlight was already gone.
- **Every highlight dict comes from `models.highlights.to_annotation`**, and every query for one from `highlight_rows` (the trash and the freeform edit form build their own). Add a field there, not in a view's own query. Lists grouped by book use `group_by_book`.
- **Calibre fields come from `JSON_EXTRACT(annot_data, '$...')`**. `toc_family_titles` is a JSON array; use `chapter_array_to_str` to join it.
- **Timestamps** are epoch seconds (float). Display them through the Jinja filters: `time_ago` with `exact_time` on hover for read times, `to_datetime` for dates.
- **Text matching ignores case and accents.** Fold both sides with `fold_text` (`fold()` in SQL), not `LIKE` or `lower()`. `foldText` in `script.js` follows the same rule.
- **One filter rule.** `models.highlights.matches_filters` decides whether an annotation passes. Queries that sample (random picks, flashback) pick ids in SQL order, filter them with the state file loaded once, and only then fetch full rows. Don't filter after a `LIMIT`. Random picks are weighted by `review_weight` (spaced repetition rules live in `app/review.py`; the stats page explains them), so they use the Efraimidis-Spirakis key method over all filtered candidates instead of `ORDER BY RANDOM()`.
- **Archived highlights are hidden everywhere except `/archived`.** This is separate from the session filters and also applies to the unfiltered views and the digest. Every query that lists or counts highlights ends its `WHERE` with `models.db.NOT_ARCHIVED` and passes `archived_ids_json(state)`, or `not_resurfaced_ids_json(state)` where [vocabulary words](../architecture/views-and-behaviour.md#filtering-tags-and-vocabulary) must be left out too. Tag counts (`count_tagged`), the trash page and `/focused?annotation_id=` include archived ones on purpose. The stats page counts them separately, and focused view with `archived=1` shows only them. Today's digest replaces archived picks (`get_or_create_digest`). The export includes them. Three exceptions drop them in Python: `get_book_annotations` (so a fully archived book isn't a 404), `annotations_by_ids` (stored digests) and `get_related_annotations` (its word index doesn't depend on the state file). A new query needs the same.
- **Long lists are paged in the route** (`paged`, `paged_books` in `app/listing.py`, `page_links` in `macros.html`), after filtering and sorting. The models return everything (except the due list, capped in `models.reviewing`), which focused view and the export need; a count in a page's heading must come from the whole list.
- Each query calls `load_state()` once and passes the dict to `read_flags(state, id)`. Don't call `load_state()` per row, don't change the dict it returns (a request shares it), and don't write the state file except through `update_state()`.

## Related

- [Data and state](../architecture/data-and-state.md)
- [Testing conventions](testing-conventions.md)
