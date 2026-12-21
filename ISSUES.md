# Issues and roadmap

The single tracker for open problems, bugs, and the feature roadmap. When you fix an item, delete it here. Git history keeps the record.

## Bugs

- **Text from PDF and EPUB files can carry artifacts, and nothing checks for them.** A highlight copies whatever the file's text layer says, and so does the context view. Go through all book files and highlights, report what is broken, and clean it up, reviewing each change.
  - Kinds to check: PDFs with no text layer (scans); fonts without a proper Unicode map, where the page looks right but copied text is unreadable (Private Use Area characters); letters spaced apart; ligature characters; soft hyphens and words split at line ends; doubled words; line breaks in mid-sentence; mojibake and replacement characters.
  - A rough first sample (2026-12-21) found scans to be the most common problem in PDFs, then spaced letters, ligatures and soft hyphens. EPUBs and existing highlights were nearly clean: a few doubled words and mid-sentence line breaks.
  - A cleanup writes to the Calibre library through Calibre's API. CLAUDE.md allows that only for the importer, so it needs a deliberate exception. Replacing a book file can move the positions of highlights already made in it, so check those first.

- **The offline digest is not confirmed to work on a phone.** The owner couldn't confirm it after it was deployed (`88d9088`, 2026-12-21). It has only passed in headless Chromium (the run-capsule driver), never on iOS. Cause unknown. Things to check:
  - Only digest addresses are answered offline. The home-screen icon opens `/`, which isn't saved, so without a connection it shows an error and the digest can only be reached from the notification.
  - The service worker is registered only by enabling notifications, and the phone has to have picked up the new `sw.js` while online.

- **1,859 highlights carry a deletion marker from a web user.** Review them and find out why they were deleted, and whether that was intentional or a mistake. The desktop viewer's copy is still live, so Capsule shows them. Known so far (local `metadata.db`, 2026-12-21):
  - They are mostly not duplicates: only 6 have the same text as another live highlight in the same book (4 of those at the same position too).
  - The markers fall on four days: 2023-03-27 (1,364), 2024-10-19 (414), 2023-01-09 (79) and 2024-06-01 (2). That suggests bulk operations, such as a sync, more than one-by-one deletion (not verified).
  - They come from 29 of the 84 books with highlights.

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
- [x] add links on stats page where makes sense: favorites should take us to faveorites page, due for review to duee page, aaarchived to archive, and anything else you think makes sense. also, On top of the favorites page, display how many highlights are favorited, accross how many books
- [x] a book page can be sorted by position in the book, with chapter headings
- [x] focused view of a single book steps through it in book order
- [ ] ability to edit existing notes, and add new notes -- should new notes be stored in calibre or no?
- [ ] refine related highlights feature; how can we make the related hls more relevant? doesnt need to be directly related.. it can be a nice metaphor, or a marginally related.. those open up the mind the most usually. can this be done somehow? maybe we need LLM calls for this? IF yes, how much would that cost? (IDeally architected in a way so they dont always re-trigger an LLM lookup..)

## Feature ideas

### Reviewing
- **Review session**: the due highlights one at a time, with a "read, next" button and a count such as "4 of 10". The due page is now a list of up to 200.
- **Swipe in focused view** to move between highlights on a phone, and keys for favorite, mark read and archive on a computer.
- **Resume focused view** where you left off in each book, instead of starting at the first highlight.
- **Review history and streak.** Show a calendar of reading days and the current streak on the stats page. Every mark is already logged (`history` in the state file); from before the log, only each highlight's last read is known.
- feature to surface highlights / books relevant to my current life. how will the app know about my current life goals / problems to solve? open to ideas on how to tackle this. pls give different approahes, with cons and pros.

### Writing and sharing

- **Add your own note to any highlight**, stored in Capsule's own files, never in Calibre.
- **Tags**, with a page per tag, to group passages about one theme across books.
- **Copy button** that puts the passage, book and author on the clipboard.
- **Share a highlight as an image card**, for passing a good passage to someone else from your phone.
- **Export to Markdown**: one book, the favorites, or a search result.
- **Capture from the phone's share sheet**: a link that opens the freeform form already filled in, used by an iOS Shortcut.
