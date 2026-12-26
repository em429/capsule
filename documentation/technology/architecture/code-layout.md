# Code layout

Paths are relative to the repo root.

- `documentation/`: project docs. Open bugs and ideas are in `documentation/backlog/`, shipped features in `documentation/product/requirements/shipped-features.md`.
- `data/ISSUES.md`: private tracker for anything about the library's contents. Gitignored, so it exists only in the main checkout, not in worktrees.
- `hooks/pre-push`: deploys when `main` is pushed (needs `core.hooksPath hooks` and `capsule.calibredb` in git config). `tests/test_pre_push.py` runs it against throwaway repos.
- `run.py`: dev entrypoint. Debugger is off and host is `127.0.0.1` unless `FLASK_DEBUG=1` / `HOST` are set.
- `config.py`: `Config` class read by `app.config.from_object`. Settings come from env vars ([configuration](configuration.md)).
- `app/__init__.py`: makes the app, registers the blueprints and starts the background threads.
- `app/routes/`: the routes, one blueprint per area (`auth`, `system`, `library`, `highlights` for card actions, `tags`, `freeform`, `trash`, `focused`, `review`, `digest`, `settings`). Endpoints are `<blueprint>.<function>`, so `url_for('library.book_annotations', …)`.
- `app/listing.py`: what the lists share: `page_filters()` (the filter menu, from the address), `favorites_only_filter()` (the star, from the session) and paging.
- `app/templating.py`: the filters and globals templates use, and `nav_section()`. `app/static_files.py`: versioned addresses for static files.
- `app/models/`: the queries over highlights (`freeform.py`, `context.py` and `meaning.py` hold the SQL for their own files). `db.py` (connection, the temp views, `NOT_ARCHIVED`), `highlights.py` (the annotation dict shape and the filter rule, `matches_filters`), then one module per thing served: `books`, `lists`, `tags`, `trash`, `reviewing`, `digest`, `stats`, `similar` (related highlights), `book_text`, `indexes`. `__init__.py` re-exports nothing; import from the module.
- `app/push.py`: Web Push (VAPID key, subscriptions, daily digest sender thread). Only runs the thread when `PUSH_SCHEDULER=1`. The service worker is `app/static/js/sw.js`, served at `/sw.js`; it also keeps the latest digest for offline use.
- `app/context.py`: the context view's matching (find a highlight in book text, cut the excerpt) and the schema of `CONTEXT_DB`. `tools/extract_context.py` writes that file on the machine with the library; the app only reads it.
- `app/export.py`: writes an export as Markdown or JSON, from `models.lists.get_export_books`.
- `app/freeform.py`: the freeform store.
- `tools/backup.py`: copies `state.json`, `freeform.db`, `push.json`, `digests.json` and `settings.json` from the Fly volume into `data/backups/`. `deploy.sh` runs it; `tests/test_backup.py` runs both against a stand-in `fly`.
- `tools/delete_from_calibre.py`: deletes purged highlights from the library (`calibre_delete.py` runs inside Calibre's Python). `tests/test_delete_calibre.py` covers it, partly against a real throwaway library.
- `tools/pdf_to_epub.py`: converts a PDF to an EPUB and moves its Readest highlights. Standalone: it imports nothing from the app and nothing else uses it. Its package is in `requirements-pdf.txt`, not in the image; `tests/test_pdf_to_epub.py` skips the conversion tests without it.
- `tools/calibre.py`: what the tools need to reach the library (its database, whether Calibre is running).
- `app/related.py`: related highlights by shared words (which words are unusual, how passages are ranked) and the word colouring. `STOPWORDS` lists everyday Hungarian and English words. `tests/test_related.py` covers it.
- `app/meaning.py`: the schema and reading of `RELATED_DB`. `tools/embed_related.py` writes that file on the machine with the library (its packages are in `requirements-related.txt`, not in the image); `tests/test_embed_related.py` covers it with a stand-in model.
- `app/login_limit.py`: how many wrong passwords an address may send.
- `app/review.py`: spaced-repetition rules (interval after each mark, pick weight). No app imports, so it can be used from `utils.py` and `app/models/`.
- `app/history.py`: reading days, streak and calendar for the stats page, from the state file. No app imports. `tests/test_history.py` covers it.
- `app/utils.py`: state-file helpers (favorite / last-read; writes go through `update_state`, which locks and renames atomically), Calibre URL builder, `to_datetime` and `chapter_array_to_str` helpers.
- `app/templates/`: Jinja templates. `base.html` holds nav, the filter dropdown, and the highlight-nav buttons. `macros.html` holds the highlight card and its buttons. `components/filter_dropdown.html` is the filter menu. `focused_empty.html` is the empty state for focused view.
- `app/static/js/script.js`: the client JS, apart from the service worker and a short inline script in `focused.html` (favorite and last-read fetches, filter menu, up/down highlight navigation). Plain vanilla JS, no bundler.
- `app/static/css/input.css` → `output.css` via Tailwind. Tailwind scans `app/templates/**/*.html` and `app/static/**/*.js`, so class names used in JS are picked up.
- `tests/`: unittest suite, one file per feature, with the shared fixture in `tests/helpers.py` ([testing conventions](../standards/testing-conventions.md)).
- `deploy.sh`, `dev.sh`: deploying, and the one-command dev server.
- `Dockerfile`, `docker-entrypoint.sh`, `fly.toml`: the image and the Fly app ([deployment](deployment.md)).
- `tools/extract_context.py`: writes `CONTEXT_DB` from the library. `tools/embed_related.py`: writes `RELATED_DB`.

## Related

- [Architecture](README.md)
- [Testing conventions](../standards/testing-conventions.md)
