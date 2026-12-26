#!/usr/bin/env bash
# Start the Capsule dev server with one command: ./dev.sh
#
# First run: creates ./venv, installs Python packages, and runs npm install.
# Later runs: only reinstalls when requirements.txt or package-lock.json changed.
# While it runs: Flask reloads on Python and template changes, and Tailwind
# rebuilds output.css on every change. Ctrl+C stops both.
#
# Settings (all optional, see documentation/technology/architecture/configuration.md):
#   AUTH_PASSWORD      login password. Prompted for if unset and you're at a terminal.
#   BOOKS_DB_PATH      Calibre metadata.db. Defaults to data/metadata.db.
#   HOST, FLASK_DEBUG  FLASK_DEBUG defaults to 1 here (auto-reload). Set 0 to turn it off.
#   NGROK              defaults to 1: starts an ngrok tunnel and prints a phone URL. Set 0 to skip.
set -euo pipefail

# Run from the repo root no matter where this is invoked from
cd "$(dirname "$0")"

# 1. Python virtualenv and packages
if [[ ! -x venv/bin/python ]]; then
  echo "==> Creating venv"
  python3 -m venv venv
fi
# Install with "python -m pip", not venv/bin/pip: if the venv was re-created with a newer python3,
# the two can point at different Python versions and packages land where the app can't import them.
# The stamp file records the last successful install. It lives in that Python's site-packages, so
# switching versions reinstalls. Also reinstall when requirements.txt is newer.
PIP_STAMP="$(venv/bin/python -c 'import sysconfig; print(sysconfig.get_path("purelib"))')/.requirements-installed"
if [[ ! -f "$PIP_STAMP" || requirements.txt -nt "$PIP_STAMP" ]]; then
  echo "==> Installing Python packages"
  venv/bin/python -m pip install -q -r requirements.txt
  touch "$PIP_STAMP"
fi

# 2. Node packages, for the Tailwind CSS build
if ! command -v npm >/dev/null 2>&1; then
  echo "npm is required to build the CSS. Install Node.js (https://nodejs.org) and run ./dev.sh again." >&2
  exit 1
fi
if [[ ! -x node_modules/.bin/tailwindcss || package-lock.json -nt node_modules/.package-lock.json ]]; then
  echo "==> Installing npm packages"
  npm install --no-audit --no-fund
fi

# 3. Settings the app needs before it will serve anything
if [[ -z "${AUTH_PASSWORD:-}" ]]; then
  if [[ -t 0 ]]; then
    read -r -s -p "Login password (AUTH_PASSWORD): " AUTH_PASSWORD
    echo
    export AUTH_PASSWORD
  fi
fi
if [[ -z "${AUTH_PASSWORD:-}" ]]; then
  echo "AUTH_PASSWORD is not set. Run: AUTH_PASSWORD=your-password ./dev.sh" >&2
  exit 1
fi

DB="${BOOKS_DB_PATH:-data/metadata.db}"
if [[ ! -f "$DB" ]]; then
  echo "Warning: no Calibre database at $DB. Pages will error until you set BOOKS_DB_PATH." >&2
fi

# Auto-reload on. run.py only reloads when FLASK_DEBUG=1.
export FLASK_DEBUG="${FLASK_DEBUG:-1}"

# 4. CSS: build once so the first page has styles, then keep rebuilding on change.
CSS_IN=app/static/css/input.css
CSS_OUT=app/static/css/output.css
echo "==> Building CSS"
node_modules/.bin/tailwindcss -i "$CSS_IN" -o "$CSS_OUT"

# Call the binary directly (not npm run), so the PID we kill on exit is tailwind itself.
node_modules/.bin/tailwindcss -i "$CSS_IN" -o "$CSS_OUT" --watch >/dev/null &
CSS_PID=$!
NGROK_PID=""
cleanup() {
  kill "$CSS_PID" 2>/dev/null || true
  [[ -n "$NGROK_PID" ]] && kill "$NGROK_PID" 2>/dev/null || true
}
trap cleanup EXIT

# 5. Optional ngrok tunnel, so a phone can reach the dev server. On by default; NGROK=0 turns it off.
NGROK_API=http://127.0.0.1:4040/api/tunnels
if [[ "${NGROK:-1}" != "0" ]]; then
  if ! command -v ngrok >/dev/null 2>&1; then
    echo "Warning: ngrok not found, running local only. Install: https://ngrok.com/download" >&2
  else
    echo "==> Starting ngrok tunnel"
    ngrok http 5000 --web-addr=127.0.0.1:4040 --log=stdout --log-format=logfmt >/dev/null 2>&1 &
    NGROK_PID=$!
    # The tunnel URL comes from ngrok's local API. Wait for it, or for ngrok to exit (e.g. no authtoken).
    PUBLIC_URL=""
    for _ in $(seq 1 20); do
      PUBLIC_URL="$(curl -s "$NGROK_API" 2>/dev/null | grep -o '"public_url":"https://[^"]*"' | head -1 | cut -d'"' -f4 || true)"
      [[ -n "$PUBLIC_URL" ]] && break
      kill -0 "$NGROK_PID" 2>/dev/null || break
      sleep 0.5
    done
    if [[ -n "$PUBLIC_URL" ]]; then
      echo "==> Phone URL: $PUBLIC_URL"
      # The Werkzeug debugger must not be reachable from the internet, so turn it off while tunnelled.
      export FLASK_DEBUGGER=0
    else
      echo "Warning: ngrok did not start. Run 'ngrok config add-authtoken <token>' (token from https://dashboard.ngrok.com) if you haven't yet." >&2
      echo "Continuing local only." >&2
      NGROK_PID=""
    fi
  fi
fi

# 6. The server runs in the foreground. Its reloader restarts it on Python changes.
echo "==> Starting Flask on http://${HOST:-127.0.0.1}:5000 (Ctrl+C to stop)"
venv/bin/python run.py
