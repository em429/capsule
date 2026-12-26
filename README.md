## Capsule for Calibre

Capsule is a webapp for encountering book highlights from the past. It can also help you review books deliberately.

Its purpose is to aid recall and facilitate serendipity.

I built Capsule because I wasn't reviewing any of my (4500+) highlights in my Calibre library. There are lots of great insights, ideas, and food for thought, mostly being slowly forgotten.

The best way to use Capsule is to run it 24/7 on a server and open it on your phone whenever you have a few minutes. It's a good alternative to news, social media, and the like.

It shows random and due highlights, one at a time or in the surrounding text of their book, and has favorites, tags, notes, search, review sessions, related passages and a daily digest. See [all features](documentation/product/description/overview.md).

### Requirements

- Python 3.12 or 3.13 (the Docker image uses 3.13)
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

Then open http://localhost:5000. Every page asks for a login, so set `AUTH_PASSWORD` first (see [Configuration](documentation/technology/architecture/configuration.md)). The server listens on `127.0.0.1` only. To open it from your phone on the same network, set `HOST=0.0.0.0`.

Capsule opens the database read-only, so it never modifies your Calibre library.

### Documentation

Everything else is in [documentation/](documentation/README.md):

- [Highlights, context view and related passages](documentation/product/description/highlights.md), the [daily digest](documentation/product/description/digest.md) and [PDF to EPUB](documentation/product/description/pdf-to-epub.md)
- [Configuration](documentation/technology/architecture/configuration.md) and [deployment, backups and deploy on push](documentation/technology/architecture/deployment.md)
- [Architecture](documentation/technology/architecture/README.md) and [testing](documentation/technology/testing/README.md)
- [Known bugs and ideas](documentation/backlog/README.md) and [shipped features](documentation/product/requirements/shipped-features.md)
