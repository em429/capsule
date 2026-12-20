# Issues and roadmap

The single tracker for open problems, bugs, and the feature roadmap. When you fix an item, delete it here. Git history keeps the record.

## Security and privacy

- **Anyone with the URL can read your library.** The Fly service is public HTTPS with no login, and anyone can read every highlight. Add authentication (HTTP basic auth, or keep the app on a private network such as Tailscale or Fly's private networking).

## Bugs

- **Null reference on pages without the filter button.** `app/static/js/script.js` reads `#filter-menu-button` without a null check, and `base.html` omits that button on `/books`, `/focused` and `/favorites`. Each of those pages logs `Cannot read properties of null (reading 'addEventListener')` once. The app still works. Add a null check at the top of the filter `DOMContentLoaded` handler.

## Performance and reliability

- **Stop re-reading the state file per row.** `is_favorite` and `get_last_read` each load and parse `state.json`, so a page that lists every highlight of a large library opens it thousands of times. Load it once per request, or move favorites and read timestamps into a small SQLite database.
- **Make state writes safe.** The state file is read, modified, and rewritten without a lock, so concurrent requests can drop updates. Moving state into SQLite would fix this too.
- **Close database connections.** `get_db_connection()` is used as a context manager, but `sqlite3`'s `with` only commits and doesn't close the connection. Wrap it in `contextlib.closing`.

## Build and deployment

- **Build the CSS in the image, or commit it.** `output.css` is gitignored and the Dockerfile doesn't build it, so a deploy from a clean checkout ships without styles. Add a Node build stage to the Dockerfile that runs the Tailwind build without `--watch`. `npm run build-css` currently always watches.
- **Shrink the Docker build context.** `.dockerignore` doesn't exclude `venv/` (about 79 MB of macOS binaries), `node_modules/`, `*.BAK`, or `.DS_Store`, and `COPY . .` sends them all.
- **Run a production server.** The Dockerfile starts `flask run`, which is Flask's development server. Use gunicorn, and set `FLASK_APP=app` explicitly rather than relying on Flask's auto-discovery. With more than one worker, set `SECRET_KEY` so the workers share sessions.
- **Pin all dependencies.** `requirements.txt` pins only Flask. Lock the full set with `pip freeze` or pip-tools, and add gunicorn.
- **Remove hardcoded paths.** `deploy.sh` hardcodes `$HOME/d/books/metadata.db`. Make it an argument or an environment variable.

## Housekeeping

- Remove `convert.py` if the migration it does is finished. It's gitignored, but it's still in the working tree.
- `package.json` has a placeholder `main` entry and a placeholder `test` script. Point the `test` script at `python3 -m unittest discover -s tests`, and fix `main`.

## Feature roadmap

- [x] ability to favorite highlights, favorites page
- [x] timestamps, linked to focused view of hl
- [x] annotation count next to book list items
- [x] focused mode
- [x] jump to focused view of book on click
- [x] automatic dark mode
- [x] flashback section
- [x] open book in Calibre epub-viewer
- [x] display notes below highlights, if any
- [x] page showing all highlights that have notes, grouped by book
- [x] jump to highlight location when opening with epub-viewer
- [ ] use ajax in focused view to avoid full-page refresh
- [ ] fix keyboard nav in focused view

## Feature ideas

- **Smarter random picks.** Weight selection toward highlights you haven't read recently, similar to spaced repetition, instead of picking uniformly at random.
- **Search** across highlights and notes.
- **Share a highlight as an image card**, for passing a good passage to someone else from your phone.
- **Daily digest.** Send three highlights by email or push notification each morning.
- **Installable on your phone.** Add a web app manifest and icons so Capsule can be added to the home screen.
- **Filters on the books page.** Currently the book list and its counts ignore the read and favorite filters. Applying them would show only books with matching highlights.
