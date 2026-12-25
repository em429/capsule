## Capsule for Calibre

Capsule is a webapp for encountering book highlights from the past. It can also help you review books deliberately.

Its purpose is to aid recall and facilitate serendipity.

I built Capsule because I wasn't reviewing any of my (4500+) highlights in my Calibre library. There are lots of great insights, ideas, and food for thought, mostly being slowly forgotten.

The best way to use Capsule is to run it 24/7 on a server and open it on your phone whenever you have a few minutes. It's a good alternative to news, social media, and the like.

### Features

- The front page shows 3 random annotations.
- The books page lists every book with highlights, a "flashback in time" section, and recently annotated books.
- Focused mode shows one annotation at a time, alone or in the surrounding text of its book. It can be limited to a single book, which it steps through from start to end. Coming back to a book opens it where you stopped stepping through it; opening a single highlight from elsewhere doesn't move that place.
- Under the focused view, see up to three related passages from other books, [matched by meaning](#related-highlights), across languages too. Where one shares unusual words with the highlight on screen, they are named, and each has its own color in the passage, in that list and in the highlight on screen. A word counts as unusual when at most 1% of your highlights have it.
- Each book has its own page with all of its highlights, in the order you made them or by position in the book under chapter headings. Highlights without a position (imported ones) are listed last.
- Favorite highlights, and view them on a favorites page.
- Archive highlights you no longer want to see. They are hidden everywhere (including stats and the digest) except the archived page, where you can restore them. The stats page shows how many there are.
- Tag highlights with **edit tags** in a card's ⋯ menu (several at once, separated by commas). Each tag has its own page that gathers its passages from all your books, and the **tags** page, under "more", lists them. A tag's page can also rename it on every highlight (renaming onto another tag merges the two, after asking) or delete it, after saying how many highlights lose it. Tags ignore case and accents, and are kept in the state file.
- The `vocabulary` tag is for words you want to look up, not reread. They stay on book pages, favorites, search, notes, archived and their tag page, but are left out of random picks, due and review sessions, the digest, flashback, related highlights and focused view of all books. The `vocabulary` tag page can still be reviewed. The stats page counts them on their own. Anything saved to the freeform collection "Vocabulary" gets the tag.
- Show notes attached to highlights, and browse all highlights that have notes.
- Add, edit or remove a highlight's note from its ⋯ menu. Capsule keeps these itself and never writes them to Calibre. If the note changes in Calibre afterwards, Calibre's is shown, with a warning and a button to see Capsule's.
- Copy a highlight from its ⋯ menu: the passage, then its author and book title, without notes.
- Share a highlight as an image: the passage with its book and author, light or dark (it starts in your device's theme). Notes are left out. Send it from the phone's share sheet (needs HTTPS) or save it. Notes, copying, sharing, archiving, opening in Calibre and editing freeform highlights are in each card's ⋯ menu.
- Search highlights and notes, and filter the book list. Both ignore case and accents, so `orkeny` finds `Örkény`.
- Tap a highlight to read it in the surrounding text of its book, on any device. See [Highlights in context](#highlights-in-context).
- Mark highlights as read. The front page, book pages, notes and search can be filtered by read / unread and favorite / non-favorite; a filter is part of that page's address and doesn't follow you to other pages.
- **Favorites only** (the star in the navigation bar) narrows the random picks, flashback on the books page (not its book lists), book pages, search, notes, the freeform list, the due page and review sessions. Each says so while it is on. It stays on until you turn it off, except that entering focused view turns it off; turned on there, it narrows that view too. A mark can be undone for ten seconds. Every read time is logged, and pages show how long ago the last one was.
- Open a highlight in the Calibre viewer at the exact location. This uses the `calibre://` link scheme, so it only works on a device with Calibre installed.
- Review due highlights one at a time: **Start review session** on the due page draws up to ten (the number is on the settings page), weighted like the random picks, with **read, next**, skip and a count. The session follows **favorites only**, and lives in the page address, so reloading keeps the same set.
- Review one book or tag from its page: **Review due** draws rounds of that size from it, and **Review all** goes through every highlight it has, due ones first, whether or not any are due.
- In focused view and review sessions, swipe left or right to move on a phone. On a computer the arrow keys move, and **f** favorites, **r** marks as read and **a** archives.
- The stats page shows your current streak and a calendar of the days you read over the last 26 weeks.
- Optional daily digest: three highlights per day at `/digest/today`, with a morning push notification (or an iOS Shortcut). See [Daily digest](#daily-digest-optional).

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
| `HIGHLIGHTS_STATE_FILE` | `data/state.json` | JSON file holding favorites, tags, archived flags, read timestamps and the log of reads. |
| `FREEFORM_DB` | `data/freeform.db` | Highlights that aren't in Calibre. |
| `CONTEXT_DB` | `data/context.db` | Text of the highlighted books, for the context view. |
| `RELATED_DB` | `data/related.db` | Each highlight's closest others by meaning. |
| `DIGEST_FILE` | `data/digests.json` | Which highlights each day's digest picked. |
| `DIGEST_TIMEZONE` | `Europe/Paris` | Time zone dates are shown in, and that decides what "today" is for the digest. |
| `PUSH_FILE` | `data/push.json` | The push key pair, subscribed devices, and the last day sent. Keep it private. |
| `SETTINGS_FILE` | `data/settings.json` | What the settings page saves. |
| `PUSH_TIME` | `08:00` | When the daily notification goes out, in `DIGEST_TIMEZONE`, until a time is saved on the settings page. |
| `PUSH_SCHEDULER` | off | Set to `1` to send the daily notification. `fly.toml` sets it. |
| `BACKGROUND_INDEX` | off | Set to `1` to build the search and related-highlight indexes at startup and after a change, not during a page view. `fly.toml` sets it. |
| `VAPID_SUBJECT` | `https://capsul.fly.dev` | Contact sent to the push service: an `https:` or `mailto:` URL. |
| `SECRET_KEY` | random at startup | Signs the Flask session cookie. Set a fixed value for any deployment, or sessions (the favorites only setting) reset on every restart. |
| `AUTH_PASSWORD` | none | Password for the login form. If unset, Capsule refuses every request (503). Use a long random value. Changing it or `AUTH_USERNAME` logs out every browser. "log out" in the "more" menu ends one browser's login and removes the digest it saved for offline use; a copy of the cookie taken earlier stays valid until the password changes. After ten wrong passwords in 15 minutes an address has to wait; sessions already logged in aren't affected. |
| `LOGIN_FAILURES_FILE` | `data/login_failures.json` | Recent wrong passwords per address. Delete it to lift a block at once. |
| `AUTH_USERNAME` | `capsule` | Username for the login form and for basic auth (used by the Shortcut). |
| `HOST` | `127.0.0.1` | Address `run.py` binds to. Use `0.0.0.0` to accept connections from other devices. |
| `FLASK_DEBUG` | off | Set to `1` to turn on auto-reload and the Werkzeug debugger in `run.py`. Don't use it on a network you don't control. |
| `FLASK_DEBUGGER` | `1` | Set to `0` to keep auto-reload but turn off the debugger. `dev.sh` does this when the ngrok tunnel is up. |

User state (favorites, tags, archived flags and read timestamps) is kept in the state file, not in your Calibre database, so the app never writes to Calibre.

### Settings

The **settings** page, under "more", sets the theme (the device's, light or dark), the text size of highlights, how many highlights the front page, a review session and the daily digest hold, how many related highlights focused view shows (0 turns them off), the time of the daily notification, and how much text the context view shows. The choices are saved on the server, so they apply on every device.

### Export

The **settings** page, under "more", downloads every highlight as Markdown or JSON, with its notes, tags and favorite mark. A book page and a tag page have the same two links for their own highlights. Archived highlights are included and marked, the trash is left out, and filters and "favorites only" don't apply.

### Freeform highlights

The **freeform** page records things that aren't in your Calibre library: passages from books Calibre doesn't have, or anything else, grouped by category. They are stored in `FREEFORM_DB` (default `data/freeform.db`, `/data/freeform.db` on Fly). They show up everywhere other highlights do, and the books page lists them under **Books** or **Other items**. Every highlight, from Calibre or freeform, has **delete** in its ⋯ menu, which asks and then moves it to the trash. The **trash** page, under "more", can restore it with its favorite, tags and read data, or delete it permanently along with them; one button deletes everything trashed more than 30 days ago, after saying how many highlights and books that is. Nothing leaves the trash by itself. (Archiving only hides a highlight.)

A Calibre highlight stays in your library while it is in the trash. Deleting it permanently hides it at once, and the next deploy deletes it from the library with Calibre's own API, after copying `metadata.db` to `data/backups/`. Close Calibre and its viewer for that deploy, or the highlights wait for a later one.

On Fly that file is the only copy of what you add there; see [Backups](#backups).

#### Capture from the share sheet (iPhone)

A Shortcut can send selected text to the freeform form, so you only add a title and tap **Add**.

1. In the **Shortcuts** app, create a shortcut named **Add to Capsule**.
2. Open its details (the ⓘ button) and turn on **Show in Share Sheet**. Under **Share Sheet Types**, leave only **Text**.
3. Add a **URL Encode** action. Its input is **Shortcut Input**.
4. Add a **Text** action containing `https://capsul.fly.dev/freeform#kind=other&text=` followed by the **URL Encoded Text** result.
5. Add an **Open URLs** action with that Text as its input.

Select a passage, tap **Share**, and pick **Add to Capsule**. The form opens in Safari, which asks you to log in the first time (the home-screen app's login isn't shared with it).

The link takes `kind` (`book` or `other`), `title`, `notes`, `tags` (comma-separated) and `text`, all after a `#`, so the passage is never sent in the address and has no length limit on the way in. `text` must come last: everything after `text=` is the passage. For a shortcut that always files under one category, add `title=Quotes&` before `text=`. Nothing is saved until you tap **Add**.

### Highlights in context

Tapping a highlight's text opens it in focused view inside the passage of its book, with the highlight marked. **show earlier** and **show later** widen one side at a time without moving your place, carrying on into the neighbouring chapter. The arrows step through the book with the passage still open, and tapping the marked text hides it. A highlight's timestamp opens focused view without the passage. This needs no Calibre on the device you're reading on. The **settings** page sets how much text is shown at first and how much each tap adds, 400 characters each to start with.

The app can't read your book files, so their text is extracted first, on the machine that has the library:

```bash
venv/bin/python -m tools.extract_context --library ~/"Calibre Library"
```

`deploy.sh` runs this for you and uploads the result, so on Fly there is nothing extra to do. Run it by hand for local use.

- Only books with highlights are extracted, as plain text, into `data/context.db`. Books that haven't changed are skipped.
- EPUB is read directly. MOBI, AZW3 and PDF are converted with Calibre's `ebook-convert` first; PDF text can come out with odd line breaks or page headers. DRM-protected files can't be read, and the tool lists the books it failed on.
- The highlight is found by searching for its text, so imported highlights with no position work too. Freeform highlights have no book, so no context.
- A highlight you just made shows its context after the next deploy (or run).
- Add `--report` to count how many of your highlights are found.

For a book whose text isn't extracted, tapping shows the chapter name, as before.

### Related highlights

Related passages are matched by meaning: a model (`bge-m3`) turns each highlight into a vector, and the closest ones from other books are its relations. It runs on the machine that has the library, not on the server, costs nothing per view and sends your highlights nowhere. Install it once:

```bash
venv/bin/pip install -r requirements-related.txt
```

`deploy.sh` then updates the matches and uploads `data/related.db`. The first run downloads the model (about 2.3 GB) and then works through every highlight, which can take most of an hour, so run `./deploy.sh` by hand that once. Later runs only work through new or edited highlights. Stopping it keeps the highlights already done. On an Intel Mac it needs Python 3.13 or older, or 3.12 or older on macOS 12 and earlier.

To run it without deploying:

```bash
venv/bin/python -m tools.embed_related --db ~/"Calibre Library/metadata.db"
```

Highlights added in the app since the last deploy, and every highlight if the packages aren't installed, are matched by unusual words in common instead.

### PDF to EPUB, with Readest highlights

`tools/pdf_to_epub.py` turns a PDF into a reflowable EPUB and moves the highlights made on it in [Readest](https://readest.com). It runs on its own, apart from the app, on the machine with the Readest library:

```bash
venv/bin/python3 -m pip install -r requirements-pdf.txt
venv/bin/python3 -m tools.pdf_to_epub --title "Some book" -o ~/Desktop
```

`--library` takes Readest's data folder, or a backup zip made in Readest, if the library isn't in its usual place. A PDF file works too: `book.pdf --annotations book-annotations.json`, with the annotations exported from Readest as JSON.

It writes an EPUB and an annotations file. Open the EPUB in Readest, then choose **Import Annotations** and the Readest file. The library itself is only read.

- Highlights are found again by their text, so colors, styles, notes and bookmarks come along. Pages with a highlight that wasn't found, or whose place is a guess (a short word that is on the page many times), are listed at the end.
- Running headers and page numbers are left out. Charts drawn with lines, table layout, links and handwriting are not carried over.
- A scanned PDF needs OCR first.

### Deployment (Fly.io)

The repo is set up to run on [Fly.io](https://fly.io) with a persistent volume for the database and state file.

- `fly.toml` defines the app (`capsul`, region `fra`), a volume (`capsul_data`) mounted at `/data`, and the paths for the database and state file.
- The app runs on one always-on 256 MB machine, so it can send the daily notification.
- `deploy.sh` also extracts the [book text](#highlights-in-context) from the same library and works out the [related highlights](#related-highlights), and uploads `context.db` and `related.db` the same way.
- `deploy.sh` starts the Fly machine if it is stopped, takes a consistent snapshot of your local `metadata.db` with SQLite's `.backup`, and uploads it, compressed, to the volume only when the volume's copy differs (compared by SHA-256). The image is built while the backup and upload run, and the upload finishes before the image is released, because replacing the machine would cut it off, and the swap happens only after the uploaded file's hash checks out. It takes your library's `metadata.db` from `git config capsule.calibredb` (see "Deploy on push"), so `./deploy.sh` is enough; `CALIBRE_DB=/path/to/metadata.db ./deploy.sh` overrides it for one run.
- `deploy.sh` [backs up](#backups) the files that exist only on the volume before it deploys.
- Set the session key once with `fly secrets set SECRET_KEY=...`. Secrets persist across deploys.
- Set the login password with `fly secrets set AUTH_PASSWORD=...`. Until it is set, the app refuses every request.
- The Docker image builds the Tailwind CSS in its own stage and serves the app with gunicorn (1 worker, 4 threads).
- The app runs as the unprivileged user `capsule`. Each start gives that user everything in `/data`. `fly ssh console` still connects as root, so pass `--user capsule` to commands that write files the app changes.

#### Backups

Favorites, tags, archived flags, read history (`state.json`), freeform highlights and notes written in Capsule (`freeform.db`), notification settings (`push.json`), past digests (`digests.json`) and the settings page's choices (`settings.json`) exist only on the Fly volume. `deploy.sh` copies them into `data/backups/` before it deploys. To do it at any other time:

```bash
venv/bin/python -m tools.backup
```

A dated copy is added only when a file has changed, and the newest 30 of each are kept. If a backup fails, the deploy goes ahead and ends with a warning. `data/` is not in git, so these copies are only on this computer.

To restore one (this replaces everything changed since that copy was made):

```bash
fly ssh console --user capsule -C "sh -c 'cat > /data/state.json.new'" < data/backups/state-YYYYMMDD-HHMMSS-ffffff.json
fly ssh console --user capsule -C "mv /data/state.json.new /data/state.json"
```

Do the same with `freeform.db` for the freeform highlights and notes.

#### Deploy on push

With the `pre-push` hook on, `git push origin main` deploys. Turn it on once, in the main checkout, after `./dev.sh` has created the venv and npm packages:

```bash
git config core.hooksPath hooks
git config capsule.calibredb "$HOME/Calibre Library/metadata.db"
```

Before the commits are sent, the hook builds the CSS, runs the tests and runs `deploy.sh`. If any step fails, the push is cancelled. Merging deploys nothing, so you can merge several branches and release them with one push.

- It only acts on pushes to `main`. It cancels the push if there are uncommitted or untracked files (outside `.claude/`), if `main` isn't checked out, or if you push from a worktree, because `deploy.sh` ships the files in the folder.
- A long deploy can outlast the connection to GitHub, so the push fails although the deploy worked. Push again: the hook remembers the deployed commit and doesn't deploy it twice.
- `git push` of `main` with no new commits syncs the library without deploying the app: it backs up, deletes purged highlights from Calibre, and uploads `metadata.db`, `context.db` and `related.db` if they changed. That runs `./deploy.sh --data-only`, which you can also run yourself.
- `git push --no-verify` pushes without deploying. `CALIBRE_DB` overrides the configured library for one push.

### Daily digest (optional)

Each day Capsule picks three highlights (the number is on the settings page) and shows them at `/digest/today`. It can push a notification to your phone each morning, or an iOS Shortcut can fetch the digest instead.

#### Push notifications

No account or third-party service is needed. The app sends straight to the browser's push service (Apple's, for an iPhone), encrypted so that service can't read it. The key pair is generated on first use and stored in `PUSH_FILE`.

1. Deploy (`./deploy.sh`). On iPhone you need iOS 16.4 or later.
2. Open Capsule in Safari, tap **Share**, then **Add to Home Screen**.
3. Open it from the home screen, go to **digest**, tap **Enable notifications**, and allow them.
4. Tap **Send a test** to check that it arrives.

The notification shows the start of the first highlight; tapping it opens that day's digest. The phone saves the latest digest when the notification arrives, so it also opens without a connection (marking and favoriting need one). Opening the app from the home screen without a connection shows it too. It goes out at the time saved on the settings page, or else at `PUSH_TIME` (`fly.toml` sets 14:00). If the app is down at that moment, it is sent when it comes back the same day.

The sender is a thread inside the app, so the machine has to stay running: `fly.toml` turns auto-stop off, which means it is billed around the clock. If you already use the Shortcut below, turn off its automation to avoid two notifications.

How the three are chosen:

- Due highlights first, weighted the same way as the random picks. Unread highlights count as due.
- If fewer than three are due, the rest come from read highlights that aren't due yet.
- Digests ignore **favorites only**, because the Shortcut can't set it.
- The first request of the day stores the picks in `DIGEST_FILE`. After that the page and the Shortcut show the same three, even if you mark them read. If you archive one of today's picks, another takes its place the next time the digest is loaded. Opening a digest never marks anything read.
- Under the picks is one more highlight, a flashback: saved within three days of the digest's date in an earlier year, or, if nothing was, any highlight at least a year old. It is the same all day, and isn't stored, so an import or an archive can change what a past day shows.
- "Today" is the date in `DIGEST_TIMEZONE`.

Routes (all need the login):

- `/digest/today`: the page, with the full highlight cards.
- `/digest/today.txt`: plain text for the Shortcut.
- `/digest/2026-12-21` and `/digest/2026-12-21.txt`: a past day's stored digest. Days with no stored digest, and future days, return 404. The digest page links to the previous and next stored day, so days you never opened are skipped.

#### Alternative: an iOS Shortcut (iPhone)

The Shortcut stores your login password, so keep the phone locked with a passcode and don't share the Shortcut.

1. Open the **Shortcuts** app and tap **+** to create a shortcut. Name it **Capsule digest**.
2. Add a **Text** action with `capsule:YOUR_PASSWORD` (your `AUTH_USERNAME` and `AUTH_PASSWORD`, separated by a colon).
3. Add a **Base64 Encode** action after it. Its input is the Text result. Leave it set to encode.
4. Add a **Text** action containing `Basic ` (with a trailing space) followed by the **Base64 Encode** result. Tap the variable chip to insert it.
5. Add a **Get Contents of URL** action:
   - URL: `https://capsul.fly.dev/digest/today.txt`
   - Tap **Show More**, then **Headers**, and add a header named `Authorization` whose value is the Text result from step 4.
6. Add a **Show Notification** action. Set the body to the **Contents of URL** result. Set the title to "Capsule".
7. Test it by tapping the shortcut. You should see a notification with three highlights. A "Login required" message means the header is wrong. Check that the username and password match your Fly secrets.
8. Go to the **Automation** tab, tap **+**, and choose **Time of Day**. Set 8:00 AM, Daily, and select the shortcut. Choose **Run Immediately** and turn off **Notify When Run**, so it doesn't ask each morning. Allow notifications for Shortcuts in Settings if they're off.

The text is built on the server, so the date is correct even if your phone is in another time zone. If the notification is truncated, open `/digest/today` in Safari instead, which shows the full cards.

On Fly.io, `fly.toml` already puts `DIGEST_FILE`, `PUSH_FILE` and `SETTINGS_FILE` on the volume so they survive deploys.

### Project layout

```
run.py                  dev entrypoint
config.py               settings from environment variables
app/__init__.py         creates the app
app/routes/             pages and actions, one blueprint per area
app/models/             SQL queries and filtering
app/utils.py            favorites / read state, digest file, Calibre URLs, template helpers
app/history.py          reading days, the streak and the calendar
app/freeform.py         highlights that aren't in Calibre
app/context.py          finds a highlight in its book's text
app/meaning.py          related highlights by meaning: the file's format
tools/                  book text extraction, related highlights, backups, deleting from Calibre
app/push.py             push notifications and the daily scheduler
app/templates/          Jinja templates (macros.html holds the highlight card)
app/static/js/          client-side behaviour (vanilla JS)
app/static/css/         Tailwind input (input.css) and generated output.css
tests/                  unittest suite (builds its own fixture database)
deploy.sh, fly.toml     Fly.io deployment
hooks/pre-push          deploys when main is pushed
ISSUES.md               open problems, bugs, and the roadmap
```

### Roadmap and known issues

The roadmap, known bugs, and open problems are tracked in [ISSUES.md](ISSUES.md).
