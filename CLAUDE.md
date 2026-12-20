# CLAUDE.md

Guidance for working in this repo. Read `README.md` for the user-facing overview and the roadmap.

## What this is

Capsule is a small single-user Flask app. It reads highlights and notes from a Calibre library's `metadata.db` and resurfaces them (random picks, focused one-at-a-time view, per-book pages, favorites, notes, flashbacks). Personal project, no multi-user concerns today.

## Commands

```bash
# Setup (venv lives in ./venv and is gitignored)
python3 -m venv venv && source venv/bin/activate
pip3 install -r requirements.txt
npm install

# Compile Tailwind (output.css is generated, gitignored, and required for styling)
npm run build-css            # watch mode; keep running while editing templates

# Run locally (http://localhost:5000)
BOOKS_DB_PATH=/path/to/calibre/metadata.db python3 run.py

# Tests: currently broken, see "Known problems" below
python3 -m unittest discover -s tests

# Deploy (Fly.io app `capsul`): snapshots metadata.db to the volume, then fly deploy
./deploy.sh
```

Pushing to `main` also triggers `.github/workflows/fly-deploy.yml`, which runs `flyctl deploy --remote-only` from a clean checkout. That path does not upload the database.

## Layout

- `run.py`: dev entrypoint (`debug=True`, `host="0.0.0.0"`).
- `config.py`: `Config` class read by `app.config.from_object`. Settings come from env vars (see below).
- `app/__init__.py`: all routes, plus `get_filter_params()` which reads filter state from the session.
- `app/models.py`: every SQL query and the annotation dict shape. Filtering happens here (`filter_annotations` / `filter_annotation`).
- `app/utils.py`: state-file helpers (favorite / last-read), Calibre URL builder, `to_datetime` and `chapter_array_to_str` helpers.
- `app/templates/`: Jinja templates. `base.html` holds nav, the filter dropdown, and the highlight-nav buttons. `macros.html` holds the highlight card and its buttons. `components/filter_dropdown.html` is the filter menu.
- `app/static/js/script.js`: all client JS (favorite and last-read fetches, filter menu, up/down highlight navigation). Plain vanilla JS, no bundler.
- `app/static/css/input.css` → `output.css` via Tailwind. Tailwind scans `app/templates/**/*.html` and `app/static/**/*.js`, so class names used in JS are picked up.
- `tests/test_app.py`: unittest suite (see Known problems).
- `convert.py`: one-off migration script for the old state format. Not part of the app.

## Architecture rules

- **The Calibre DB is read-only.** `get_db_connection()` opens it with `mode=ro`. Never write to it.
- **User state lives outside the DB**, in a JSON file keyed by annotation id as a string: `{"<id>": {"favorite": bool, "last_read": float|null}}`. Path comes from `HIGHLIGHTS_STATE_FILE`.
- **Filter state lives in the Flask session**: `favorite_filter` and `read_filter` are `True`, `False`, or absent (off). Set only via `GET /apply_filters`.
- **Annotation dicts are built by hand in `models.py`** with the same keys across queries. If you add a field, update every query and the templates that read it.
- **Calibre fields come from `JSON_EXTRACT(annot_data, '$...')`**. `toc_family_titles` is a JSON array; use `chapter_array_to_str` to join it.
- **Timestamps** are epoch seconds (float). Display them through the `to_datetime` Jinja filter.
- **Calibre links** use the `calibre://view-book/...` scheme. They only work on a machine with Calibre installed.

## Conventions

- Commit messages use conventional prefixes seen in history: `feat:`, `fix:`, `refactor:`, `style:`, `chore:`.
- Styling is Tailwind utility classes with `dark:` variants. Keep light and dark modes both working.
- Reuse macros in `macros.html` rather than duplicating highlight markup.
- Prefer `url_for` for new links. `macros.html` still hardcodes `/book/...`; don't copy that pattern.

## Known problems (verified)

- **Favorites and read-state will not persist on Fly.** `fly.toml` sets `STATE_FILE=/data/state.json`, but `config.py` only reads `HIGHLIGHTS_STATE_FILE`. The app falls back to `data/state.json` relative to `/app`. `data/` is in `.dockerignore`, so that directory doesn't exist in the image. Fix by reading `STATE_FILE` in `config.py` or renaming the key in `fly.toml`. Verify on the machine before changing it.
- **Tests don't import.** `tests/test_app.py` imports `load_favorites` from `app/utils.py`, which doesn't exist. The suite also needs a real `data/metadata.db` (absent from this checkout) and hardcoded IDs (`55`, `12`, `1`). The toggle-route test writes to the real state file, so back up `data/state.json` before running it.
- **`/focused` returns 500 when "All Books" has no highlights.** It indexes `annotations[0]` on an empty list.
- **Flashback breaks on Feb 29.** `get_flashback_annotations` uses `current_date.replace(year=...)`, which raises `ValueError` when the target year isn't a leap year.
- **Filters are applied after sampling.** `get_random_annotations` takes `ORDER BY RANDOM() LIMIT 1000`, then filters in Python, so a narrow filter can return fewer than 3 results even when matches exist. Focused view, books, and flashback ignore filters entirely.
- **`toggleFilter()` in `script.js` is dead code.** It calls `/toggle_filter/`, which doesn't exist.
- **`load_state()` runs per annotation.** `is_favorite` and `get_last_read` each re-read and parse `state.json`, so a page costs about two file reads per row. Load once per request if you touch this area.
- **Security defaults are unsafe for a public deploy.** `SECRET_KEY` falls back to `"secret"` and `fly.toml` doesn't set it. Nothing requires login, and the Fly service is public HTTPS.
- **`run.py` exposes the Werkzeug debugger** on all interfaces (`debug=True`, `host="0.0.0.0"`). Only run it on a trusted network.
- **Compiled CSS isn't in git.** `app/static/css/output.css` is gitignored, and neither the Dockerfile nor the GitHub Action runs a Tailwind build. A clean CI deploy ships without styles.
- **`.dockerignore` doesn't exclude `venv/`**, so the local macOS venv (about 79 MB) goes into the build context via `COPY . .`.
- **`deploy.sh` hardcodes `$HOME/d/books/metadata.db`** as the source.

## Working in this repo

- Don't commit or print `data/metadata.db`, `data/state.json`, or highlight content from them. These are personal data and are gitignored.
- When you add a per-annotation lookup, watch the file-read cost described above.
- Keep changes focused. Don't refactor unrelated templates or CSS while fixing one thing.
