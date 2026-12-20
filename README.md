## Capsule for Calibre

Capsule is a webapp for encountering book highlights from the past. It can also help you review books deliberately.

Its purpose is to aid recall and facilitate serendipity.

I built Capsule because I wasn't reviewing any of my (4500+) highlights in my Calibre library. There are lots of great insights, ideas, and food for thought, mostly being slowly forgotten.

The best way to use Capsule is to run it 24/7 on a server and open it on your phone whenever you have a few minutes. It's a good alternative to news, social media, and the like.

### Features

- The front page shows 3 random annotations.
- The books page lists every book with highlights, a "flashback in time" section, and recently annotated books.
- Focused mode shows one annotation at a time. It can be limited to a single book.
- Each book has its own page with all of its highlights.
- Favorite highlights, and view them on a favorites page.
- Show notes attached to highlights, and browse all highlights that have notes.
- Mark highlights as read, and filter by read / unread and favorite / non-favorite.
- Open a highlight in the Calibre viewer at the exact location. This uses the `calibre://` link scheme, so it only works on a device with Calibre installed.

### Requirements

- Python 3.12 (the Docker image uses 3.12.6)
- Node.js and npm (only for building the Tailwind CSS)
- A Calibre library. Capsule reads `metadata.db` from the root of the library folder.

### Getting started

```bash
# 1. Python dependencies
python3 -m venv venv
source venv/bin/activate
pip3 install -r requirements.txt

# 2. Compile the CSS (output.css is generated and not committed)
npm install
npm run build-css        # watches for changes; leave it running while you work

# 3. Run the app, pointing it at your Calibre database
BOOKS_DB_PATH=/path/to/calibre/metadata.db python3 run.py
```

Then open http://localhost:5000.

Capsule opens the database read-only, so it never modifies your Calibre library.

### Running the tests

```bash
python3 -m unittest discover -s tests
```

The tests build their own small fixture database and a temporary state file, so they don't need your library and don't touch your favorites.

### Configuration

All settings are environment variables.

| Variable | Default | Purpose |
| --- | --- | --- |
| `BOOKS_DB_PATH` | `data/metadata.db` | Path to Calibre's `metadata.db`. Opened read-only. |
| `HIGHLIGHTS_STATE_FILE` | `data/state.json` | JSON file holding favorites and read timestamps. |
| `SECRET_KEY` | `secret` | Signs the Flask session cookie. Set a random value for any deployment that isn't purely local. |

User state (favorites and read timestamps) is kept in the state file, not in your Calibre database, so Capsule never writes to Calibre.

### Deployment (Fly.io)

The repo is set up to run on [Fly.io](https://fly.io) with a persistent volume for the database and state file.

- `fly.toml` defines the app (`capsul`, region `fra`), a volume (`capsul_data`) mounted at `/data`, and the paths for the database and state file.
- `deploy.sh` takes a consistent snapshot of your local `metadata.db` with SQLite's `.backup`, uploads it to the volume, swaps it in atomically, and then runs `fly deploy`. Edit `SRC` in the script to point at your library.
- Pushing to `main` triggers a GitHub Action that deploys code only. It needs a `FLY_API_TOKEN` repository secret.

### Project layout

```
run.py                  dev entrypoint
config.py               settings from environment variables
app/__init__.py         routes
app/models.py           SQL queries and filtering
app/utils.py            favorites / read state, Calibre URLs, template helpers
app/templates/          Jinja templates (macros.html holds the highlight card)
app/static/js/          client-side behaviour (vanilla JS)
app/static/css/         Tailwind input (input.css) and generated output.css
tests/                  unittest suite (builds its own fixture database)
deploy.sh, fly.toml     Fly.io deployment
```

### Feature Roadmap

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

### Potential improvements

These came out of a review of the code.

#### Security and privacy

1. **Anyone with the URL can read your library.** The Fly service is public HTTPS with no login, and anyone can change favorites and read state. Add authentication (HTTP basic auth, or keep the app on a private network such as Tailscale or Fly's private networking).
2. **Set a real `SECRET_KEY` in production.** The default is `"secret"`, and `fly.toml` doesn't set one. Use `fly secrets set SECRET_KEY=...`.
3. **Don't expose the debugger.** `run.py` starts Flask with `debug=True` on `0.0.0.0`, which exposes the Werkzeug debugger on every interface. Read debug mode from an environment variable and default to `127.0.0.1`.
4. **Use POST for state changes.** `/apply_filters` changes session state with a GET request. Once login exists, add CSRF protection to the POST routes as well.

#### Performance and reliability

5. **Stop re-reading the state file per row.** `is_favorite` and `get_last_read` each load and parse `state.json`, so a page that lists every highlight of a large library opens it thousands of times. Load it once per request, or move favorites and read timestamps into a small SQLite database.
6. **Make state writes safe.** The state file is read, modified, and rewritten without a lock, so concurrent requests can drop updates. Item 5 would fix this too.
7. **Close database connections.** `get_db_connection()` is used as a context manager, but `sqlite3`'s `with` only commits and doesn't close the connection. Wrap it in `contextlib.closing`.

#### Build and deployment

8. **Build the CSS in the image, or commit it.** `output.css` is gitignored and no step builds it, so a clean CI deploy goes out without styles. Add a Node build stage to the Dockerfile that runs the Tailwind build without `--watch`. `npm run build-css` currently always watches.
9. **Shrink the Docker build context.** `.dockerignore` doesn't exclude `venv/` (about 79 MB of macOS binaries), `node_modules/`, `*.BAK`, or `.DS_Store`, and `COPY . .` sends them all.
10. **Run a production server.** The Dockerfile starts `flask run`, which is Flask's development server. Use gunicorn, and set `FLASK_APP=app` explicitly rather than relying on Flask's auto-discovery.
11. **Pin all dependencies.** `requirements.txt` pins only Flask. Lock the full set with `pip freeze` or pip-tools, and add gunicorn.
12. **Remove hardcoded paths.** `deploy.sh` hardcodes `$HOME/d/books/metadata.db`. Make it an argument or an environment variable.

#### Housekeeping

13. Remove `convert.py` if the migration it does is finished. It's gitignored, but it's still in the working tree.
14. `package.json` has a placeholder `main` entry and a placeholder `test` script. Point the `test` script at `python3 -m unittest discover -s tests`, and fix `main`.

#### Feature ideas

- **Smarter random picks.** Weight selection toward highlights you haven't read recently, similar to spaced repetition, instead of picking uniformly at random.
- **Search** across highlights and notes.
- **Share a highlight as an image card**, for passing a good passage to someone else from your phone.
- **Daily digest.** Send three highlights by email or push notification each morning.
- **Installable on your phone.** Add a web app manifest and icons so Capsule can be added to the home screen.
- **Filters on the books page.** Currently the book list and its counts ignore the read and favorite filters. Applying them would show only books with matching highlights.
