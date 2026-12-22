# Issues and roadmap

The single tracker for open problems, bugs, and the feature roadmap. When you fix an item, delete it here. Git history keeps the record.

This repo is public. Anything about the library's contents (titles, counts, findings from the data) goes in `data/ISSUES.md` instead, which is never committed.

## Bugs

- **The offline digest is not confirmed to work on a phone.** The owner couldn't confirm it after it was deployed (`88d9088`, 2026-12-21). It has only passed in headless Chromium (the run-capsule driver), never on iOS. Cause unknown. Things to check:
  - Only digest addresses are answered offline. The home-screen icon opens `/`, which isn't saved, so without a connection it shows an error and the digest can only be reached from the notification.
  - The service worker is registered only by enabling notifications, and the phone has to have picked up the new `sw.js` while online.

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
- [x] trash for deleted highlights, Calibre's and freeform: restore, delete permanently, or delete everything trashed over 30 days ago after saying how many across how many books
- [x] a `vocabulary` tag for words to look up: listed in books, favorites, search, notes, archived and its tag page, left out of everything that resurfaces highlights, counted on its own in stats; highlights saved to the Vocabulary collection get it
- [ ] refine related highlights feature; how can we make the related hls more relevant? doesnt need to be directly related.. it can be a nice metaphor, or a marginally related.. those open up the mind the most usually. can this be done somehow? maybe we need LLM calls for this? IF yes, how much would that cost? (IDeally architected in a way so they dont always re-trigger an LLM lookup..)

## Feature ideas

### Reviewing
- feature to surface highlights / books relevant to my current life. how will the app know about my current life goals / problems to solve? open to ideas on how to tackle this. pls give different approahes, with cons and pros.
