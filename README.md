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

The quickest way is one command. It creates the venv and installs the Python and npm packages the first time (and again only when `requirements.txt` or `package-lock.json` changes), builds the CSS, and starts the server with auto-reload:

```bash
AUTH_PASSWORD=your-login-password BOOKS_DB_PATH=/path/to/calibre/metadata.db ./dev.sh
```

If you leave out `AUTH_PASSWORD`, the script asks for it. `BOOKS_DB_PATH` defaults to `data/metadata.db`. While it runs, Flask restarts on Python and template changes, and Tailwind rebuilds the CSS on every change. Reload the browser tab to see JS or CSS changes. Ctrl+C stops everything.

It also starts an [ngrok](https://ngrok.com) tunnel and prints a public `https://…` URL, so you can open the dev server on your phone without deploying. Set it up once:

1. Install ngrok (`brew install ngrok`, or the download from ngrok.com).
2. Sign up at ngrok.com, copy your authtoken from the dashboard, and run `ngrok config add-authtoken <token>`.

If ngrok isn't installed or has no authtoken, the script warns and runs locally only. Set `NGROK=0` to skip the tunnel. While the tunnel is up, the Werkzeug debugger is turned off (auto-reload stays on), because the debugger must not be reachable from the internet. The URL is public, but every page still asks for the login.

The steps below do the same thing by hand.

```bash
# 1. Python dependencies
python3 -m venv venv
source venv/bin/activate
pip3 install -r requirements.txt

# 2. Compile the CSS (output.css is generated and not committed)
npm install
npm run build-css        # watches for changes; leave it running while you work

# 3. Run the app, pointing it at your Calibre database
AUTH_PASSWORD=your-login-password BOOKS_DB_PATH=/path/to/calibre/metadata.db python3 run.py
```

Then open http://localhost:5000. Every page asks for a login, so set `AUTH_PASSWORD` first (see Configuration). The server listens on `127.0.0.1` only. To open it from your phone on the same network, set `HOST=0.0.0.0`.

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
| `SECRET_KEY` | random at startup | Signs the Flask session cookie. Set a fixed value for any deployment, or sessions (your filter settings) reset on every restart. |
| `AUTH_PASSWORD` | none | Password for the login prompt on every page. If unset, Capsule refuses every request (503). Use a long random value. |
| `AUTH_USERNAME` | `capsule` | Username for the login prompt. |
| `HOST` | `127.0.0.1` | Address `run.py` binds to. Use `0.0.0.0` to accept connections from other devices. |
| `FLASK_DEBUG` | off | Set to `1` to turn on auto-reload and the Werkzeug debugger in `run.py`. Don't use it on a network you don't control. |
| `FLASK_DEBUGGER` | `1` | Set to `0` to keep auto-reload but turn off the debugger. `dev.sh` does this when the ngrok tunnel is up. |

User state (favorites and read timestamps) is kept in the state file, not in your Calibre database, so Capsule never writes to Calibre.

### Deployment (Fly.io)

The repo is set up to run on [Fly.io](https://fly.io) with a persistent volume for the database and state file.

- `fly.toml` defines the app (`capsul`, region `fra`), a volume (`capsul_data`) mounted at `/data`, and the paths for the database and state file.
- `deploy.sh` takes a consistent snapshot of your local `metadata.db` with SQLite's `.backup`, uploads it to the volume, swaps it in atomically, and then runs `fly deploy`. Set `CALIBRE_DB` to your library's `metadata.db`: `CALIBRE_DB="$HOME/Calibre Library/metadata.db" ./deploy.sh`.
- Set the session key once with `fly secrets set SECRET_KEY=...`. Secrets persist across deploys.
- Set the login password with `fly secrets set AUTH_PASSWORD=...`. Until it is set, the app refuses every request.
- The Docker image builds the Tailwind CSS in its own stage and serves the app with gunicorn (2 workers).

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
ISSUES.md               open problems, bugs, and the roadmap
```

### Roadmap and known issues

The roadmap, known bugs, and open problems are tracked in [ISSUES.md](ISSUES.md).
