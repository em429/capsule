# CLAUDE.md

Guidance for working in this repo. Read `README.md` for the user-facing overview. Open problems and the roadmap are in `ISSUES.md`; problems with the library data are in `data/ISSUES.md`.

## What this is

Capsule is a small single-user Flask app. It reads highlights and notes from a Calibre library's `metadata.db` and resurfaces them (random picks, focused one-at-a-time view, per-book pages, favorites, notes, flashbacks). Personal project, no multi-user concerns today.

The owner is the sole user. Don't add multi-user setup: no accounts, roles, sign-up, or per-user state. A single shared login is the right level of access control.

## Commands

```bash
# One-command dev server: sets up venv/npm if needed, builds CSS (watching), runs Flask with auto-reload, starts an ngrok tunnel (NGROK=0 to skip; debugger off while tunnelled)
AUTH_PASSWORD=your-login-password BOOKS_DB_PATH=/path/to/calibre/metadata.db ./dev.sh

# Setup by hand (venv lives in ./venv and is gitignored)
python3 -m venv venv && source venv/bin/activate
pip3 install -r requirements.txt
npm install

# Compile Tailwind (output.css is generated, gitignored, and required for styling)
npm run build-css            # watch mode; keep running while editing templates

# Run locally (http://localhost:5000)
AUTH_PASSWORD=your-login-password BOOKS_DB_PATH=/path/to/calibre/metadata.db python3 run.py

# Tests: builds its own fixture database and temp state file; no real library needed
python3 -m unittest discover -s tests

# Deploy (Fly.io app `capsul`): starts the machine if stopped, backs up the volume's
# own files (tools/backup.py), snapshots metadata.db, updates the context and related files, uploads each only when the volume's copy differs (SHA-256), then runs fly deploy
./deploy.sh   # library from `git config capsule.calibredb`; CALIBRE_DB=/path/to/metadata.db overrides

# The owner's usual way to deploy: push main (hooks/pre-push; setup in README.md).
# With nothing new to push it runs ./deploy.sh --data-only instead.
git push origin main
```

## Layout

- `ISSUES.md`: the public tracker for open problems, bugs, and the roadmap. Delete a bug or open problem when you fix it; check off features in the roadmap instead (see "Working in this repo").
- `data/ISSUES.md`: private tracker for anything about the library's contents. Gitignored, so it exists only in the main checkout, not in worktrees.
- `hooks/pre-push`: deploys when `main` is pushed (needs `core.hooksPath hooks` and `capsule.calibredb` in git config). `tests/test_pre_push.py` runs it against throwaway repos.
- `run.py`: dev entrypoint. Debugger is off and host is `127.0.0.1` unless `FLASK_DEBUG=1` / `HOST` are set.
- `config.py`: `Config` class read by `app.config.from_object`. Settings come from env vars (see below).
- `app/__init__.py`: makes the app, registers the blueprints and starts the background threads.
- `app/routes/`: the routes, one blueprint per area (`auth`, `system`, `library`, `highlights` for card actions, `tags`, `freeform`, `trash`, `focused`, `review`, `digest`, `settings`). Endpoints are `<blueprint>.<function>`, so `url_for('library.book_annotations', …)`.
- `app/listing.py`: what the lists share: `page_filters()` (the filter menu, from the address), `favorites_only_filter()` (the star, from the session) and paging.
- `app/templating.py`: the filters and globals templates use, and `nav_section()`. `app/static_files.py`: versioned addresses for static files.
- `app/models/`: every SQL query. `db.py` (connection, the temp views, `NOT_ARCHIVED`), `highlights.py` (the annotation dict shape and the filter rule, `matches_filters`), then one module per thing served: `books`, `lists`, `tags`, `trash`, `reviewing`, `digest`, `stats`, `similar` (related highlights), `book_text`, `indexes`. `__init__.py` re-exports nothing; import from the module.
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
- `app/static/js/script.js`: all client JS (favorite and last-read fetches, filter menu, up/down highlight navigation). Plain vanilla JS, no bundler.
- `app/static/css/input.css` → `output.css` via Tailwind. Tailwind scans `app/templates/**/*.html` and `app/static/**/*.js`, so class names used in JS are picked up.
- `tests/`: unittest suite, one file per feature. `tests/helpers.py` has the Calibre-shaped SQLite fixture and `CapsuleTestCase`, which builds it with a temp state file in `setUpClass`; import from it as `tests.helpers`. Don't import one test class from another test file, or its tests run twice.

## Architecture rules

- **The app never writes to the Calibre DB.** `get_db_connection()` opens it with `mode=ro`. The exception is `tools/delete_from_calibre.py`, run on the machine with the library and writing through Calibre's own API, which deletes highlights the owner deleted for good. Highlights under the annotation user `readwise` in the library came from a one-time import.
- **Freeform highlights live in `FREEFORM_DB`** (`app/freeform.py`), a second SQLite file the app does write. The temp views union it in, and each collection appears as a book with a negative id (`b.kind` is `book` or `other`), so ordinary queries include it without extra code. Book routes use `<int(signed=True):book_id>`.
- **Deleting a highlight moves it to the trash**: a freeform one gets `deleted_at`, a Calibre one a `calibre_trash` row in `FREEFORM_DB`. The views leave both out (and a collection with nothing else in it), so no query has to; `get_trash_items` reads them back. State entries stay until deletion for good (`/trash`), the only thing that calls `forget_state`. A Calibre highlight deleted for good keeps its row with `purged = 1`, and `tools/delete_from_calibre.py`, run by `deploy.sh` before it copies `metadata.db`, deletes it from the library.
- **Notes written in Capsule live in `FREEFORM_DB` too** (`note_edits`, keyed by `annot_id`, each with `base`, Calibre's note at the time). The view shows Capsule's while Calibre's still equals `base` or is empty. Once Calibre's changes to something else, `notes` is Calibre's and `capsule_note` holds Capsule's. A freeform highlight's note is just its own `notes` column. `/note/<id>` returns the card's notes (`note_block`) so the page changes in place.
- **Book text for the context view lives in `CONTEXT_DB`**, built from the library by `tools/extract_context.py` and uploaded by `deploy.sh`. The app can't read book files. Highlights are located by their text; `spine_index` / `start_cfi` only say where to look first. Bump `EXTRACTOR_VERSION` when extraction changes.
- **Related highlights are matched by meaning, ahead of time.** The server runs no model: `deploy.sh` runs `tools/embed_related.py` on the snapshot and uploads each highlight's nearest others (`RELATED_DB`). A highlight the file doesn't cover, or whose text has changed since, falls back to shared words. Archived, vocabulary, favorites only and one-per-book are applied at request time, so the file holds many more neighbours than are shown. Change the model and its checksums together; vectors are cached per model.
- **The context view is a mode of focused view** (`/focused?…&context=1`), not a page of its own. `annotation_id` always shows that highlight, even when the scope or archiving would leave it out, since the user asked for that one; an unknown id is a 404. A single book is stepped through in book order (`models.book_order`, shared with the book page's `?sort=position`), all books newest first. The arrows link to neighbours by `annotation_id`, never by `index`, because positions shift when the list changes or the highlight on screen isn't in it. Moving within the context (arrows, show earlier / later, hiding it) replaces the history entry, so one "back" leaves the view. Each side of the excerpt is widened on its own (`earlier`, `later`), and the longer excerpt is swapped into the page with the mark kept in place, so listeners inside `[data-excerpt]` must be on the document.
- **A book's place moves only by stepping.** Focused view's arrow links carry `moved=1`, and only that saves the place; `/focused?book_id=…` without `index` or `annotation_id` opens there. A timestamp, search result or related passage is a glance and must not add `moved`. All books and the archive keep no place.
- **Review sessions are stateless.** `/review` draws due ids (`models.reviewing.pick_review_ids`) and redirects to `?ids=…&at=…`; the list in the URL is the session. Marking goes through `/update_last_read`, and "read, next" is offered only while the highlight is due, so going back can't mark it twice. `book_id=` or `tag=` draws from one book or tag. With `all=1` the session is every highlight in it, too many to list, so the address holds `seed`, `since` and `at` (the id shown, or `end`) and `models.reviewing.get_review_walk` works the order out on each step. The order must not depend on anything that marking changes.
- **Pages showing one highlight page with `data-step`.** `script.js` answers arrow keys, `f`/`r`/`a` and swipes wherever a link has `data-step="prev"` or `"next"`; add `data-end` where there is nothing further. A swipe drags the first `.highlight` and locks scrolling, so its `touchmove` listener can't be passive. Steps inside a session or the context view replace the history entry.
- **A highlight card shows only favorite and "mark as read".** Other actions go in its "⋯" menu, each marked `data-menu-item` so choosing it closes the menu. The menu is on the page once (`card_menu_items` in `macros.html`, in a `<template>`): a card has only its button and the data the actions need (`card_menu`), and `fillCardMenu` in `script.js` copies the items in when it is first opened, so call it before pressing one from code. Icons are symbols in `components/icons.html`, used with the `icon` macro. Keep per-card markup small: long lists repeat it hundreds of times. `script.js` closes every `details[data-menu]` (the nav's "more" too) on Escape or a tap elsewhere.
- **The share image is drawn in the browser** (`drawShareImage` in `script.js`), so it works on the saved digest. It reads the passage from the card's `data-highlight-text` element (the menu's `data-share-text` in the context view, which has none), and title and authors from the menu's data, which comes from `book_info()`. Notes stay out of it.
- **A highlight may have no position** (`spine_index` / `start_cfi` are NULL for imported and freeform ones). Don't build a viewer link for those.
- **A highlight's id is Calibre's `annot_id`, never `annotations.id`.** Calibre re-inserts a book's rows when the viewer saves, so row ids change. Queries read the temp views from `models.db._create_views`, which expose `annot_id` as `id`. State keys starting `row:` are old row ids whose highlight was already gone.
- **User state lives outside the DB**, in a JSON file keyed by that id: `{"<id>": {"favorite": bool, "archived": bool, "last_read": float|null, "read_count": int, "interval_days": int, "history": [float], "previous": {…}, "place": float, "tags": [str]}}`. `read_count` and `interval_days` may be missing on entries written before they were added; read them through `read_count(state, id)` and `read_interval(state, id)`, which fill in defaults. `history` is every read time (the stats page's streak and calendar count it); `previous` holds what the latest mark overwrote, for undo. Only `update_last_read` and `undo_last_read` write these. `place` is when focused view last stepped to the highlight (`save_place`). Path comes from `HIGHLIGHTS_STATE_FILE`.
- **Page filters live in the page's address** (`?fav=yes|no&read=read|unread`), so they never carry over to another page. Links that stay on the page (book sort, search pages and form) add `**filter_args()`; links elsewhere don't.
- **"Favorites only" lives in the Flask session** (`favorites_only`), set by the star in the navigation bar via `POST /favorites_only`. It narrows the random picks, book pages, search, notes, the freeform list, tag pages, flashback, the due page and review session draws. It wins over the menu's `fav` filter (`listing_filters()`), and the menu hides that choice meanwhile. Entering focused view turns it off: a `/focused` request without `stay=1` pops it (except `archived=1`), so every link from inside focused view to focused view must carry `stay=1`.
- **The service worker saves one page: the latest digest.** It tells digest pages by their `X-Digest-Day` header, and serves the copy only when the network fails: for digest addresses, and for `/` (the home-screen icon), where it also shows the page's `data-offline-note` line. A file the digest page loads must be in `ASSETS` in `sw.js`, or it is missing offline. Test offline behavior with the driver in `.claude/skills/run-capsule/`: Playwright's `setOffline` leaves service workers online.
- **The navigation bar has two lists** in `base.html`: everyday links, and the ones behind "more". A new page marks its link through `nav_section()` in `app/templating.py` if its endpoint isn't the link's own.
- **Requests share one process.** gunicorn runs one worker with four threads, so anything kept in memory between requests must be safe to read and replace from several threads (the related-words index is swapped in one assignment). File writes go through `_locked_update`, whose `flock` holds between threads too.
- **The Fly machine is always on.** The daily push is sent from a thread inside the app, so don't turn `auto_stop_machines` back on.
- **Every page needs a login, except `/static/`, `/sw.js` and `/healthz`** (Fly's health check, set in `fly.toml`). `require_login` in `app/routes/auth.py` accepts either a session cookie (`login`, set by the `/login` form, lasts a year; a keyed fingerprint of the username and password, so changing either ends old sessions; `POST /logout` clears it) or HTTP basic auth with `AUTH_USERNAME` / `AUTH_PASSWORD`. Browsers are redirected to `/login`. Scripts get a 401 and send basic auth, as the iOS Shortcut does. Static files (icons, manifest, CSS, JS) are public because iOS fetches the home-screen icon without cookies. Wrong passwords are counted per address in `LOGIN_FAILURES_FILE` (`app/login_limit.py`); ten in 15 minutes and that address gets 429, logged-in sessions excepted. With `AUTH_PASSWORD` unset it returns 503, so local runs need it exported. Tests set it in `CapsuleTestCase.setUpClass`; the basic-auth header is sent from `setUp`.
- **Every POST needs the CSRF token.** The token lives in the session and is embedded in the `csrf-token` meta tag in `base.html`. Send it as the `X-CSRFToken` header (`postHeaders()` in `script.js`), or as a `csrf_token` form field (the login form). Without it the route returns 403.
- **The session holds only the login, `favorites_only` and the CSRF token.** Favorites and read marks live in the state file, so they survive a restart. If `SECRET_KEY` changes (it's random per process when unset), the cookie stops verifying: favorites only resets to off, and any page still open with the old token gets 403 on favorite/read clicks until it's reloaded. Set `SECRET_KEY` in production with `fly secrets set`.
- **Settings the owner changes in the app are in `SETTINGS_FILE`**, a JSON file; `utils.SETTINGS` names each with its default and range. Read one with `read_setting` (`setting()` in templates), which falls back to the default. Settings from env vars (`config.py`) are for whoever deploys.
- **An export (`/export`) is a copy of everything**: archived and vocabulary highlights are in it, marked, filters and "favorites only" don't apply, and the trash is left out.
- **A tag is its folded name.** Spellings that differ only in case or accents are one tag, written as first added (`add_tags`). Tag pages are `/tag?name=…` and hide archived highlights; "favorites only" narrows them, the page filters don't. Renaming and deleting a whole tag change archived highlights too, so their counts (`count_tagged`) include them. Deleting, and renaming onto another tag, go through `tag_confirm.html` first. Every highlight card carries the tag row (`components/tags.html`), which the add and remove routes send back as HTML, so it is written only once.
- **The `vocabulary` tag is never resurfaced** (`utils.VOCABULARY_TAG`): random picks, due, review draws, digest, flashback, related highlights, focused view of all books and the stats numbers leave those highlights out (`not_resurfaced_ids_json` in place of `archived_ids_json`); the stats page counts them apart. Book and collection pages and lists, focused view of one book, favorites, search, notes, archived, the freeform list and tag pages keep them. A new view that samples or counts highlights needs the same. Saving into the "Vocabulary" freeform collection adds the tag. A review of one tag keeps them, and so does a review of a book that has nothing else (`models.reviewing._reviewable_ids`).
- **Text matching ignores case and accents.** Fold both sides with `fold_text` (`fold()` in SQL), not `LIKE` or `lower()`. `foldText` in `script.js` follows the same rule.
- **One filter rule.** `models.highlights.matches_filters` decides whether an annotation passes. Queries that sample (random picks, flashback) pick ids in SQL order, filter them with the state file loaded once, and only then fetch full rows. Don't filter after a `LIMIT`. Random picks are weighted by `review_weight` (spaced repetition rules live in `app/review.py`; the stats page explains them), so they use the Efraimidis-Spirakis key method over all filtered candidates instead of `ORDER BY RANDOM()`.
- **Archived highlights are hidden everywhere except `/archived`.** This is separate from the session filters and also applies to the unfiltered views and the digest. Every query that lists or counts highlights ends its `WHERE` with `models.db.NOT_ARCHIVED` and passes `archived_ids_json(state)`. The stats page counts them separately, and focused view with `archived=1` shows only them. Today's digest replaces archived picks (`get_or_create_digest`). The export includes them. Three exceptions drop them in Python: `get_book_annotations` (so a fully archived book isn't a 404), `annotations_by_ids` (stored digests) and `get_related_annotations` (its word index doesn't depend on the state file). A new query needs the same.
- **Which views filter:** the front page, book pages, notes and search take the page filters; all of those, focused view (with its related highlights, not `archived=1`), the freeform list, tag pages, flashback, the due page and a review session's draw (not the ids already in its URL) take "favorites only". Everything else is unfiltered. The digest is read by an iOS Shortcut that sends no session cookie, so it can't carry filters. A view that filters calls the `filter_notice` or `favorites_notice` macro, so the user can see why highlights are missing.
- **The related-words index and search's folded text are cached in memory** (`models.db.LibraryCache`), per process, because working them out is too slow per page view. Each is rebuilt when `DB_PATH` or `FREEFORM_DB` changes on disk (time or size): by the thread `BACKGROUND_INDEX=1` starts, or else by the request that needs it. Neither holds anything from the state file; archiving is applied per request. Folded text is keyed by the original text, so it can't give a stale answer.
- **Long lists are paged in the route** (`paged`, `paged_books` in `app/listing.py`, `page_links` in `macros.html`), after filtering and sorting. The models return everything, which focused view and the export need; a count in a page's heading must come from the whole list.
- **Static files are linked with `url_for`**, which adds `?v=<content hash>`; a request with the current hash is cached for a year. A hardcoded `/static/…` address (`sw.js`, the manifest) is checked with the server every time, and the service worker matches by path, ignoring the hash.
- **Every highlight dict comes from `models.highlights.to_annotation`**, and every query for one from `highlight_rows`. Add a field there, not in a view's own query. Lists grouped by book use `group_by_book`.
- **Calibre fields come from `JSON_EXTRACT(annot_data, '$...')`**. `toc_family_titles` is a JSON array; use `chapter_array_to_str` to join it.
- **Timestamps** are epoch seconds (float). Display them through the `to_datetime` Jinja filter.
- **Calibre links** use the `calibre://view-book/...` scheme. They only work on a machine with Calibre installed.

## Conventions

- Commit messages use conventional prefixes seen in history: `feat:`, `fix:`, `refactor:`, `style:`, `chore:`, `test:`, `docs:`.
- Styling is Tailwind utility classes with `dark:` variants. Keep light and dark modes both working. `dark:` follows the device unless `<html data-theme>` says otherwise (`darkMode` in `tailwind.config.js`), so don't write `prefers-color-scheme` queries by hand.
- An element showing a highlight's passage has the class `passage-text`, which the text size setting styles.
- Whenever you add or change a class in a template or JS file, rebuild `output.css` (`npx tailwindcss -i ./app/static/css/input.css -o ./app/static/css/output.css`, or keep `npm run build-css` running). Tailwind only emits classes that exist at build time, so a stale build leaves new styles missing.
- Reuse macros in `macros.html` rather than duplicating highlight markup.
- Prefer `url_for` for new links. `macros.html` still hardcodes `/book/...`; don't copy that pattern.

## Working in this repo

- Known problems are in `ISSUES.md` and `data/ISSUES.md`. Check both before picking up work, and remove a bug or open problem when you fix it.
- **The repo is public.** Titles, counts, ids or findings from the owner's library never go in code, docs, `ISSUES.md`, commit messages or branch names. Track such problems in `data/ISSUES.md`.
- **Git flow: agents commit, the owner merges.** Commit on a branch (or a worktree branch) without asking, then stop and report the branch name and what changed. Never merge into `main`, push, open a pull request or run `deploy.sh`, unless the owner explicitly asks for that specific action.
- **Pushing `main` deploys.** `hooks/pre-push` builds the CSS, runs the tests and then `deploy.sh`; a failure cancels the push. Even with nothing new, a push uploads the library (`deploy.sh --data-only`). It is one more reason not to push.
- **Track every feature in the roadmap.** When you implement a feature, add it to the "Feature roadmap" in `ISSUES.md` as a checked item (`- [x] ...`), whether it was already listed or not. If it was listed under "Feature ideas", move it to the roadmap and delete the idea. Roadmap items are never deleted; they stay checked as a record of what shipped. Do this in the same change as the feature.
- Don't commit or print `data/metadata.db`, `data/state.json`, or highlight content from them. These are personal data and are gitignored.
- Each query calls `load_state()` once and passes the dict to `read_flags(state, id)`. Don't call `load_state()` per row, don't change the dict it returns (a request shares it), and don't write the state file except through `update_state()`.
- **The deployed app isn't root.** `docker-entrypoint.sh` gives `/data` to the user `capsule` on each start, then runs gunicorn as that user. `fly ssh console` still connects as root: pass `--user capsule` to a command that writes a file the app changes (JSON files are written 0600).
- **Docker copies only what the app needs.** The Dockerfile's runtime stage copies `app/`, `config.py` and `docker-entrypoint.sh` (plus the built CSS) and nothing else. If an edit adds a top-level file or folder the app reads at runtime, add it to that `COPY` in the same change, or the deployed image will be missing it.
- Keep changes focused. Don't refactor unrelated templates or CSS while fixing one thing.
