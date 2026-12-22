---
name: run-capsule
description: Build, run, start, test, drive and screenshot the Capsule Flask app. Use when asked to run capsule, start the app, build the CSS, run its tests, take a screenshot of its pages, or click through the running app.
---

Capsule is a Flask web app. The agent path is a browser driver: `driver.mjs` builds the CSS, writes a fixture Calibre library, starts Flask on a free port with temp data, drives Chromium through a real flow, saves screenshots, and stops the server.

All paths below are relative to the repo root (`/Users/qirpi/AOR/Programs/capsule`).

## Prerequisites

Verified on this Mac (Darwin, Node 20.18.1):

```bash
node --version
```

- Node 20+ and npm.
- Python 3.12 or 3.13 with venv.
- A Chromium binary. The driver uses `/usr/local/bin/chromium` (Homebrew Caskroom) when it exists. Otherwise set `CAPSULE_CHROME=/path/to/chromium`.

## Setup

Python dependencies. The repo's `venv/` already exists here; for a clean machine, create it:

```bash
python3 -m venv venv && venv/bin/pip install -r requirements.txt
```

Node dependencies for the app (Tailwind) and for the driver (`playwright-core`, kept out of the app's `package.json`):

```bash
npm install
cd .claude/skills/run-capsule && npm install && cd -
```

## Build

The CSS is generated and gitignored, so `up` builds it every time. To build it by hand:

```bash
node_modules/.bin/tailwindcss -i app/static/css/input.css -o app/static/css/output.css --minify
```

## Run (agent path)

One command runs everything, then stops the server:

```bash
node .claude/skills/run-capsule/driver.mjs run
```

Expected output ends with `smoke: all checks passed`. Exit code is 0 on pass, 1 on failure. Any browser error (page exception or console error) fails the run.

To keep the server up while you poke at it:

```bash
node .claude/skills/run-capsule/driver.mjs up
node .claude/skills/run-capsule/driver.mjs smoke
node .claude/skills/run-capsule/driver.mjs down
```

Commands:

| command | what it does |
|---|---|
| `run` | `up`, then `smoke`, then `down` (stops the server it started, even if `smoke` fails) |
| `up` | Builds CSS, writes a fresh fixture library, starts Flask on a free port and prints the address. Refuses if this checkout already has a server running |
| `smoke` | Runs the browser flow against the running server and writes screenshots |
| `down` | Stops the server started by `up` |

Each `smoke` pass checks: the front page shows 3 highlights; one tap favorites and a second takes it back, without a question; a favorite and a read mark are written to the state file; a read mark can be undone, and the offer expires; the front page under favorites+read filters returns exactly the one highlight that passes both and says which filters are on; those filters don't follow to another page, and "clear" turns them off; the "favorites only" star narrows the due page, a book page and search, is off on entering focused view and applies there once turned on, and "show all" turns it off; the digest page offers notifications with an active service worker; its day links step to a past digest and back; a highlight can be archived and restored; a capture link fills in the freeform form, through the login; freeform highlights can be added; a deleted one goes to the trash, is restored, and is deleted for good after a confirmation; a Calibre highlight is trashed from its card after a confirmation and restored; tapping a highlight opens focused view with its context, "show earlier" and "show later" add text without moving the page, the arrows keep it open, tapping the passage hides it, one "back" returns, and the timestamp opens the view without it; a book page switches between date order and position in the book, with chapter headings; the books list and search match author names; search marks what matched and splits long results into pages; focused view suggests a related passage, which opens on a tap; the navigation marks the current page, fits one line on a 375px phone and opens and closes its "more" menu; the stats cards open their pages and the favorites page counts its highlights; a setting is saved on the settings page and export downloads a file; a theme picked there overrides the device's and the text size applies to passages; `f`, `r`, `a` and the arrows work in focused view, and a book's "focus" link resumes where that left off; a review session marks, undoes, skips and ends, and one "back" leaves it; swipes move through focused view and a session on a touch screen, where the card follows the finger beside an arrow without scrolling the page; a card keeps only favorite and "mark as read" outside its "⋯" menu; a note is added, edited and emptied from the card menu; "copy text" puts a passage, from a book or freeform, on the clipboard with its source and without its note; a highlight is shared as an image (drawn, in the light or dark theme, saved, handed to the share sheet) and the keys leave the page alone while its preview is open; the stats page shows the streak and a calendar that fits 375px; a long link wraps instead of widening a phone's page; a tag typed on a card gathers passages from two books on its page, presses no shortcuts while typed, and can be removed, and a whole tag is renamed, merged after asking, and deleted after saying how many highlights lose it; and the latest digest, saved by the service worker on install and on a push, opens with the server unreachable, also from the front page.

Screenshots go to `.claude/skills/run-capsule/.run/shots/` (gitignored):

```bash
ls .claude/skills/run-capsule/.run/shots/
```

Files: `01-random.png`, `02-books.png`, `03-book.png`, `04-filtered-random.png`, `04b-favorites-due.png`, `05-favorites-books.png`, `05b-favorites-search.png`, `05c-favorites-focused.png`, `07-digest.png`, `07b-past-digest.png`, `08-archived.png`, `09-freeform.png`, `10-other-items.png`, `11-context.png`, `11b-context-hidden.png`, `12-context-dark.png`, `12b-context-wider.png`, `13-books-by-author.png`, `14-search-by-author.png`, `15-undo.png`, `16-search-marks.png`, `17-search-page-2.png`, `18-search-page-2-dark.png`, `19-trash.png`, `19b-trashed-card.png`, `19c-trash-calibre.png`, `20-more-menu.png`, `21-more-menu-dark.png`, `22-offline-digest.png`, `23-related.png`, `24-related-dark.png`, `25-stats-links.png`, `26-stats-links-dark.png`, `27-favorites-summary.png`, `28-book-by-position.png`, `29-book-by-position-dark.png`, `30-review.png`, `31-review-undo.png`, `32-review-dark.png`, `33-review-done.png`, `34-history.png`, `35-history-dark.png`, `36-capture.png`, `36-share-dialog.png`, `37-share-image.png`, `38-share-dialog-long-dark.png`, `39-share-image-long-dark.png`, `40-card-menu.png`, `41-card-menu-dark.png`, `42-share-dialog-picked-dark.png`, `43-note-dialog.png`, `44-copied.png`, `44-tag-card.png`, `45-tag-page.png`, `46-tag-edit-dark.png`, `47-tag-merge.png`, `48-tag-manage.png`, `49-tag-delete.png`, `50-long-link.png`, `51-swipe.png`, `52-swipe-dark.png`, `53-settings.png`, `54-settings-phone-dark.png`, `55-book-export.png`, `56-forced-dark-larger.png`. Open one with the Read tool to check the page actually rendered.

The same `.run/` folder holds the server log (`server.log`), its port (`server.port`) and the fixture library and state (`metadata.db`, `state.json`). The driver never reads or writes `data/`.

To drive something the driver doesn't cover, add a step to `smoke` in `driver.mjs` (it uses Playwright's `page` API) rather than writing a new script.

## Run (human path)

Starts the dev server on `127.0.0.1:5000` with the debugger off. Replace the path with your library's `metadata.db`. Add `HOST=0.0.0.0` to reach it from another device:

```bash
AUTH_PASSWORD='your-login-password' BOOKS_DB_PATH=/path/to/calibre/metadata.db venv/bin/python run.py
```

`AUTH_PASSWORD` is required. Without it every page returns 503. Use the same value as your Fly secret, or any value you choose for local use. The login username is `AUTH_USERNAME` (default `capsule`). The browser asks for it on first visit.

Open http://localhost:5000. Stop with Ctrl-C. Without `BOOKS_DB_PATH`, it reads `data/metadata.db`, and state goes to `data/state.json`. Headless agents should not use this path, because it runs on a fixed port and writes to your real data.

## Test

```bash
venv/bin/python -m unittest discover -s tests
```

Expected: `OK`. The suite builds its own fixture database and temp state file, so it doesn't need a real library and doesn't touch `data/`.

## Gotchas

- **The port changes on every `up`.** It is any free port, so sessions in different worktrees can run at once and a dev server on 5000 is left alone. Read it from `up`'s output or `.run/server.port`; set `CAPSULE_PORT` to force one.
- **One server per checkout.** Sessions that need one each should work in separate worktrees.
- **Filter changes load a new page**, and the favorites star reloads it after a `fetch`. Wait for the expected DOM state (the driver uses `waitForFunction`), don't assert right after the click.
- **Front page is random.** The driver checks with filters that have exactly one match, so it is deterministic.
- **Deleting for good calls `confirm()`.** Playwright dismisses dialogs unless a handler accepts them.
- **`setOffline` leaves service workers online,** and `waitForFunction` doesn't wait for a promise. The offline step shuts a proxy instead, and polls the cache from Node.
- **Tailwind output is gitignored.** A fresh checkout looks unstyled until the CSS is built. `up` does this for you.
- **`run.py` binds `127.0.0.1` with the debugger off.** `HOST=0.0.0.0` exposes it to the network, and `FLASK_DEBUG=1` turns on the debugger. Use either only on a trusted network.
- **Every route needs a login.** `up` starts the test server with `AUTH_USERNAME=capsule` and `AUTH_PASSWORD=run-capsule`. These are throwaway values for the test server only, not your Fly secret. The browser context sends them as an `Authorization` header, and the smoke run checks that an anonymous request gets 401. `curl` against the test server needs `-u capsule:run-capsule`.
- **State endpoints need a CSRF token.** `POST /favorites_only` and `POST /toggle_favorite/<id>` return 403 without the `X-CSRFToken` header. The token is in `<meta name="csrf-token">` on any page. `GET /favorites_only` returns 405. `driver.mjs` shows how to send it.

## Troubleshooting

- **`server is not running; run "up" first`**: `smoke` needs a running server. Run `up` first, or use `run`.
