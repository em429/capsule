# Issues and roadmap

The single tracker for open problems, bugs, and the feature roadmap. When you fix an item, delete it here. Git history keeps the record.

This repo is public. Anything about the library's contents (titles, counts, findings from the data) goes in `data/ISSUES.md` instead, which is never committed.

## Scores

**E** is effort: 1 is a few lines, 2 is one area with its test, 3 is several files, 4 is a new module or data store, 5 is a new subsystem or an open design question. **V** is value: high, mid or low. Within each section, the items worth doing first come first.

## Bugs

- **The login form can redirect to another site.** `next=/<tab>/example.com` passes the check in `login()` and comes back as `Location: //example.com`. Reject control characters, or keep the target only if `urlsplit` gives it no scheme or host. (E1, V high)
- **Dates are shown in the server's time zone.** `to_datetime` and `exact_time` use local time, which is UTC on Fly, so highlight times are an hour or two off and late ones show the wrong day. Use `DIGEST_TIMEZONE`, as the digest and streak do. (E1, V high)
- **"open in Calibre" always asks for EPUB.** `generate_calibre_url` hardcodes the format (and the library name `books`), though each highlight has its own `format`. (E1, V mid)
- **The "open in Calibre" link is not escaped.** `macros.html` marks it `| safe`, and the CFI in it comes from the book file, so a quote in an element id breaks out of the attribute. Drop `| safe`. (E1, V mid)
- **⌘, Ctrl or Alt with ↑/↓ is taken over on list pages**, so "jump to top" and similar don't work. The list-page key handler in `script.js` lacks the modifier check that focused view has. (E1, V low)
- **A highlight saved by two Calibre users is listed and counted twice**, on book pages, search, notes, stats and in random picks. Calibre keeps a row per user; only tags and related highlights merge them. Keep one row per `annot_id` in `models._create_views`, so that every query gets it. (E2, V low)
- **The offline digest is not confirmed to work on a phone.** (E2, V mid) The owner couldn't confirm it after it was deployed (`88d9088`, 2026-12-21). It has only passed in headless Chromium (the run-capsule driver), never on iOS. Cause unknown. Things to check:
  - Only digest addresses are answered offline. The home-screen icon opens `/`, which isn't saved, so without a connection it shows an error and the digest can only be reached from the notification.
  - The service worker is registered only by enabling notifications, and the phone has to have picked up the new `sw.js` while online.

## Improvements

Delete an item when it is done. Timings are from a made-up library of 5,000 highlights in 100 books, run on the development Mac; nothing was timed on the Fly machine.

### Performance

| Change | E | V |
|---|---|---|
| All-books focused view builds every highlight to show one (about 0.3 s per arrow press). Query only ids and timestamps, then load the one shown. | 2 | high |
| A page reads the state and digest files 5 to 9 times, and `migrate_row_ids` reads it and the digests before every request, static files included. Load it once into `flask.g`, and check for migration once per process. | 1 | high |
| Cards weigh about 9 KB of HTML each, so favorites, notes and due pages reach 2 to 3 MB. Compressed transfer is small, but a phone still has to build it all. Define each icon once as an SVG `<symbol>`, and fill the "⋯" menu when it is first opened. | 2 | high |
| Favorites, notes, book, tag and archived pages have no paging. Page them as search does. | 2 | mid |
| The first focused view after a data change builds the related-words index (about 0.9 s, once in each worker). Build it in the background at startup and after a change. | 2 | mid |
| Run gunicorn with 1 worker and 4 threads instead of 2 sync workers: one copy of the index on a 256 MB machine, and two slow requests no longer block everything. Check memory before and after. | 1 | mid |
| Search folds every highlight on every query (about 0.4 s). Keep the folded text in memory, rebuilt like the related index. | 2 | mid |
| Static files are sent `no-cache`, so every page asks about each again. Add a version to their URLs and cache them for a year; the service worker's `ASSETS` matching has to still work. | 2 | low |

### Security and reliability

| Change | E | V |
|---|---|---|
| Nothing slows down password guessing. Limit failed logins, both on the form and with basic auth. | 2 | high |
| Favorites, tags, notes and freeform highlights are backed up only when you deploy. Run `tools.backup` on a schedule (launchd), and include `push.json` and `digests.json`. | 1 | high |
| The session cookie has no `Secure` or `SameSite` setting. Set both (not `Secure` on the plain-http dev server). | 1 | mid |
| Changing the password leaves old sessions logged in for up to a year, and there is no logout. Tie the session to a hash of the password and add a logout link. | 2 | mid |
| Run the tests on GitHub Actions for each branch; they need no library. | 1 | mid |
| Add own 404 and error pages with a link home. The home-screen app has no back button. | 1 | mid |
| Add a public `/healthz` and a Fly health check, so a broken deploy is noticed. | 1 | mid |
| The image runs as root. Add a user, and make sure it can still write to the volume. | 2 | low |
| Update the pinned Python base image and packages. | 1 | low |
| The favorite and ↑/↓ buttons have no accessible names, and the favorite button doesn't report its state. | 1 | low |

### Refactors

| Change | E | V |
|---|---|---|
| Nine functions in `models.py` build the annotation dict by hand. Use one `_annotation(row, state)` and one group-by-book helper. Do this before the next new field. | 2 | high |
| Retire one-time code once it has done its job: `app/migrate.py` (after checking the server's state file has no row-id keys), `app/seed.py`, `tools/import_readwise.py`. | 1 | mid |
| Split the routes in `app/__init__.py` into blueprints, and `models.py` by what it serves. | 3 | low |
| Split `tests/test_app.py` (2,400 lines) by feature, with the fixture in one module. | 2 | low |
| Small cleanups: `url_for` instead of hardcoded `/book/`, move the CSS that `script.js` injects into `input.css`, remove the unused `get_last_read`. | 1 | low |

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
- [x] search accross highlights
- [x] spaced repetition with stats
- [x] search on the books page, right below the 'Books' heading; the list filters as you type (flashback and recently annotated books are not filtered)
- [x] installable on your phone: web app manifest and icons, so Capsule can be added to the home screen
- [x] make a 'due' page that only displays highlights due for review
- [x] filters stay on the page they are set on, and a "favorites only" star narrows the lists, search, flashback and review
- [x] daily digest: three highlights per day at `/digest/today`, picked due-first and stored per day so the page and the iOS Shortcut show the same ones. The Shortcut pulls `/digest/today.txt` (documented in the README)
- [x] one-command dev server (`./dev.sh`): sets up venv and npm packages on first run, builds CSS, and reloads Flask on every change
- [x] ngrok tunnel from `./dev.sh` (on by default, `NGROK=0` to skip), so the dev server can be opened on a phone without deploying
- [x] daily push notification with the digest, sent by the app itself (installed home-screen app, enable on the digest page)
- [x] ability to archive highlights. do not display these anywhere by default, but add an archived page and a navbar item that displays them
- [x] import highlights from Readwise. write a one time use tool that matches each book to a calibre item (do this as a manual step for each book), and add the highlights to the calibre DB. this should be a shell tool. provide a special case when the book is not in calibre: use should be able to set a the book manually. this should probably be not stored in the calibre db, but in a separate "freeform highlights" database. make a separate page called 'freeform' where only these highlights are show, and new ones can be added, with title, and a type: physical book or 'recorded item' or smth better name, This is for recording highlights from physical books, or just recording things i want to remember into categories.
- [x] after the above is done, change the books page to include physical books in the books section, and add the 'other items' section. not under it, but books should become a button (text is good, but fade out the inactive one) and have the 'other items' show up right next to it. when each is clicked it changes the view to only show those. other items should just show the categories, with the number of highlights and the 'focus' link, just as with books.
- [x] display books in context when run on fly.io too, not just locally when calibre is installed: tapping a highlight shows it in the surrounding text of the book, on any device. `tools/extract_context.py` extracts the text of highlighted books (`deploy.sh` runs it and uploads it)
- [x] books search in books page to search in author name too, and also search page to search in author name too as an option
- [x] deploy on push: pushing `main` runs the tests and `deploy.sh` through a git `pre-push` hook on the machine with the Calibre library; merging stays a manual approval
- [x] previous and next day links on the digest page, stepping through the days that have a stored digest
- [x] the freeform form keeps the type and title after adding a highlight, so several passages from one source don't need them retyped
- [x] delete a freeform highlight from its edit page, after a confirmation; its favorite, archive and read data go with it
- [x] show when a filter is on: a line such as "unread only · clear" on every view the filters apply to, so missing highlights don't look lost
- [x] back up `state.json` and `freeform.db` from Fly into `data/backups/` on every deploy, or by hand with `python3 -m tools.backup`
- [x] search ignores case and accents (`orkeny` finds `Örkény`): highlight text, notes, authors, book titles and the books page filter
- [x] undo "mark as read" for ten seconds after the tap
- [x] log every read time, for a future reading history and streak view
- [x] search results mark the matched words, and long result lists are split into pages of 50
- [x] context view merged into focused view: opened from the timestamp it shows the highlight alone, opened by clicking the text it shows it in context. The arrows keep the context open, and tapping the marked passage hides it
- [x] favorite with one tap, without an "Are you sure?" prompt
- [x] read times shown as how long ago ("3 weeks ago"), with the date on hover
- [x] the navigation bar marks the current page and keeps the less used links in a "more" menu
- [x] the latest digest is kept on the phone, so the notification opens without a connection
- [x] related highlights under the focused view: passages from other books that share unusual words with this one
- [x] color each shared word on the related highlight cards, the same in every card and in its "Shares" list
- [x] the highlight in the focused view colors its shared words to match the related cards
- [x] add links on stats page where makes sense: favorites should take us to faveorites page, due for review to duee page, aaarchived to archive, and anything else you think makes sense. also, On top of the favorites page, display how many highlights are favorited, accross how many books
- [x] a book page can be sorted by position in the book, with chapter headings
- [x] focused view of a single book steps through it in book order
- [x] review session: up to 10 due highlights one at a time, with "read, next", skip and a count, started from the due page
- [x] swipe left or right to move between highlights in focused view and review sessions; on a computer the arrows move and f, r, a favorite, mark read and archive
- [x] focused view of a book resumes where you stopped stepping through it
- [x] reading history on the stats page: the current streak and a 26-week calendar of reading days
- [x] share a highlight as an image card: a preview of the passage, book and author, to send from the phone's share sheet or save
- [x] pick a light or dark share image; a ⋯ menu on each card for share, archive, open in Calibre and edit
- [x] capture from the phone's share sheet: an iOS Shortcut opens the freeform form already filled in with the shared text
- [x] "copy text" in each card's ⋯ menu puts the passage, author and book title on the clipboard
- [x] add, edit and remove a highlight's note from its ⋯ menu, kept in Capsule; if Calibre's note changes afterwards it is shown, with a warning and a button for Capsule's
- [x] tags on highlights, with a page per tag that groups passages about one theme across books, and a list of all tags
- [x] rename, merge or delete a whole tag from its page
- [x] a `vocabulary` tag for words to look up: listed in books, favorites, search, notes, archived and its tag page, left out of everything that resurfaces highlights, counted on its own in stats; highlights saved to the Vocabulary collection get it
- [ ] refine related highlights feature; how can we make the related hls more relevant? doesnt need to be directly related.. it can be a nice metaphor, or a marginally related.. those open up the mind the most usually. can this be done somehow? maybe we need LLM calls for this? IF yes, how much would that cost? (IDeally architected in a way so they dont always re-trigger an LLM lookup..) (E4, V high; the approaches are under "Feature ideas")

## Feature ideas

### Getting highlights in and out
- **Sync without deploying.** A `sync.sh` that only uploads `metadata.db` and `context.db`, run by launchd when the library changes, so new highlights appear the same day. (E2, V high)
- **Export** highlights, notes, tags and favorites as Markdown or JSON: all of them, one book or one tag. (E2, V high)
- **Add from a photo of a page**: an iOS Shortcut reads the text from the picture and opens the freeform form, using the capture link that exists. Mostly a README recipe. (E1, V mid)
- **Tags in the freeform form**, so a passage can be tagged as it is captured. (E1, V mid)

### Reviewing
- **Review one tag or one book**: a review session drawn only from it. (E2, V high)
- **Show me less (or more) of a book**: a per-book weight on random picks and the digest. (E2, V mid)
- **One flashback in the digest**: make one of the three a highlight from this week in an earlier year. (E1, V mid)
- **Pairs**: two highlights from different books side by side, with a box for what connects them, saved as a note. (E3, V mid)
- **Dated reflections** on a highlight, so you can see how your reading of it changed. (E3, V low)
- feature to surface highlights / books relevant to my current life. how will the app know about my current life goals / problems to solve? open to ideas on how to tackle this. pls give different approahes, with cons and pros.
  - *You write what is on your mind, matched by words.* A text box, matched as related highlights are. Free, private, and quick to build; misses anything said in other words, and you have to keep it up to date. (E2)
  - *The same, matched by meaning.* Embeddings computed on the Mac during deploy and uploaded like `context.db`, so page views cost nothing. Finds paraphrases, and also improves related highlights; needs a model that handles both Hungarian and English, and a new build step. (E4)
  - *An LLM picks.* Once a week, send your text and a shortlist, and store the picks with a reason for each. Best at metaphors and sideways links, which the related-highlights item below also asks for; costs money per run and sends your highlights to a provider. (E4)
  - *Guess from what you do.* Lean toward the tags and books of recent favorites and new highlights. Nothing to write; it narrows toward what you already read. (E2)
  - Suggested order: the text box first, to see whether the feature is used at all, then embeddings.
