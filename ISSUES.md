# Issues and roadmap

The single tracker for open problems, bugs, and the feature roadmap. When you fix an item, delete it here. Git history keeps the record.

This repo is public. Anything about the library's contents (titles, counts, findings from the data) goes in `data/ISSUES.md` instead, which is never committed.

## Scores

**E** is effort: 1 is a few lines, 2 is one area with its test, 3 is several files, 4 is a new module or data store, 5 is a new subsystem or an open design question. **V** is value: high, mid or low. Within each section, the items worth doing first come first.

## Bugs

- **A highlight saved by two Calibre users is listed and counted twice**, on book pages, search, notes, stats and in random picks. Calibre keeps a row per user; only tags and related highlights merge them. Keep one row per `annot_id` in `models.db._create_views`, so that every query gets it. (E2, V low)
- **The offline digest is not confirmed to work on a phone.** (E2, V mid) The owner couldn't confirm it after it was deployed (`88d9088`, 2026-12-21). It has only passed in headless Chromium (the run-capsule driver), never on iOS. Cause unknown. Things to check:
  - The service worker is registered only by enabling notifications, and the phone has to have picked up the new `sw.js` while online.

## Improvements

Delete an item when it is done.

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
- [x] after ten wrong passwords in 15 minutes, an address has to wait, on the login form and with basic auth
- [x] faster pages: the state, digest and push files are read once per request, and checked for old ids only after they change
- [x] faster focused view of all books: only the highlight on screen is loaded in full
- [x] buttons to the very top and bottom of a list with more than five highlights; ⌘, Ctrl and Alt with the arrows are the browser's again
- [x] the backup also copies the notification settings and past digests (`push.json`, `digests.json`)
- [x] back up `state.json` and `freeform.db` from Fly into `data/backups/` on every deploy, or by hand with `python3 -m tools.backup`
- [x] search ignores case and accents (`orkeny` finds `Örkény`): highlight text, notes, authors, book titles and the books page filter
- [x] undo "mark as read" for ten seconds after the tap
- [x] log every read time, for a future reading history and streak view
- [x] search results mark the matched words, and long result lists are split into pages of 50
- [x] context view: 400 characters on each side to start, **show earlier** / **show later** add 400 to one side without losing the scroll position, and carry on across chapter files
- [x] context view merged into focused view: opened from the timestamp it shows the highlight alone, opened by clicking the text it shows it in context. The arrows keep the context open, and tapping the marked passage hides it
- [x] favorite with one tap, without an "Are you sure?" prompt
- [x] read times shown as how long ago ("3 weeks ago"), with the date on hover
- [x] the navigation bar marks the current page and keeps the less used links in a "more" menu
- [x] the latest digest is kept on the phone, so the notification opens without a connection
- [x] without a connection, the home-screen app opens on the saved digest
- [x] related highlights under the focused view: passages from other books that share unusual words with this one
- [x] color each shared word on the related highlight cards, the same in every card and in its "Shares" list
- [x] the highlight in the focused view colors its shared words to match the related cards
- [x] add links on stats page where makes sense: favorites should take us to faveorites page, due for review to duee page, aaarchived to archive, and anything else you think makes sense. also, On top of the favorites page, display how many highlights are favorited, accross how many books
- [x] a book page can be sorted by position in the book, with chapter headings
- [x] focused view of a single book steps through it in book order
- [x] review session: up to 10 due highlights one at a time, with "read, next", skip and a count, started from the due page
- [x] swipe left or right to move between highlights in focused view and review sessions; on a computer the arrows move and f, r, a favorite, mark read and archive
- [x] a swipe moves the highlight with your finger, with an arrow showing where it leads, and the page no longer scrolls under it
- [x] focused view of a book resumes where you stopped stepping through it
- [x] reading history on the stats page: the current streak and a 26-week calendar of reading days
- [x] share a highlight as an image card: a preview of the passage, book and author, to send from the phone's share sheet or save
- [x] pick a light or dark share image; a ⋯ menu on each card for share, archive, open in Calibre and edit
- [x] capture from the phone's share sheet: an iOS Shortcut opens the freeform form already filled in with the shared text
- [x] "copy text" in each card's ⋯ menu puts the passage, author and book title on the clipboard
- [x] authors are shown under the title on book pages, in focused view and under the book headings of favorites, notes, archived and tag pages, and beside each title in the books list
- [x] add, edit and remove a highlight's note from its ⋯ menu, kept in Capsule; if Calibre's note changes afterwards it is shown, with a warning and a button for Capsule's
- [x] tags on highlights, with a page per tag that groups passages about one theme across books, and a list of all tags
- [x] rename, merge or delete a whole tag from its page
- [x] trash for deleted highlights, Calibre's and freeform: restore, delete permanently, or delete everything trashed over 30 days ago after saying how many across how many books
- [x] a `vocabulary` tag for words to look up: listed in books, favorites, search, notes, archived and its tag page, left out of everything that resurfaces highlights, counted on its own in stats; highlights saved to the Vocabulary collection get it
- [x] own error pages with a link home, so the home-screen app is never stuck
- [x] a public `/healthz` that Fly checks, so a deploy that can't read the library is noticed
- [x] lighter highlight cards, so long lists build faster on a phone: icons are drawn once, and the "⋯" menu is filled when first opened
- [x] tags can be typed in the freeform form, and added, renamed or removed when editing a freeform highlight
- [x] `git push` with nothing new to push syncs the library without deploying the app
- [x] one gunicorn worker with four threads: less memory on the small machine, and a slow page no longer holds up the next
- [x] log out from the "more" menu, and changing the password ends every older login
- [x] export highlights, notes, tags and favorites as Markdown or JSON: all of them, one book or one tag
- [x] a settings page under "more", with how much text the context view shows at first and per **show earlier** / **show later**
- [x] more on the settings page: theme, text size of highlights, highlights on the front page, in a review session and in the digest, how many related highlights to show (or none), and the notification time
- [x] review one book or tag: its due highlights in rounds of ten, or all of them in one session, vocabulary words included
- [x] the Calibre library's folder name, used by "open in Calibre", is a setting
- [x] quicker deploys: the backup and the sync checks make fewer `fly ssh` calls, `metadata.db` is uploaded compressed, and the image builds while the data syncs
- [x] faster pages: long lists (favorites, notes, book, tag, archived) are split into pages of 50, the search and related-highlight indexes are built in the background, and static files are cached for a year under versioned addresses
- [x] one flashback under the digest: a highlight from this week in an earlier year, or else any at least a year old, on the page and in the Shortcut's text
- [ ] refine related highlights feature; how can we make the related hls more relevant? doesnt need to be directly related.. it can be a nice metaphor, or a marginally related.. those open up the mind the most usually. can this be done somehow? maybe we need LLM calls for this? IF yes, how much would that cost? (IDeally architected in a way so they dont always re-trigger an LLM lookup..) (E4, V high; the approaches are under "Feature ideas")

## Feature ideas

### Getting highlights in and out
- **Add from a photo of a page**: an iOS Shortcut reads the text from the picture and opens the freeform form, using the capture link that exists. Mostly a README recipe. (E1, V mid)

### Tags
- **Suggest tags, existing and new.** Two parts, which can be built separately. Suggestions are only offered: nothing is tagged until you accept it. (E5, V high)
  - *On one highlight* (focused view): existing tags that fit the passage, each added with one tap. A first version can compare its unusual words with those of each tag's highlights, as related highlights do; it needs tags that already have a few highlights each, and misses the same idea said in other words.
  - *Across the library* (a page of its own): scan all highlights, find themes that recur across books, and propose a tag for each, with the highlights it would cover, to accept, rename, trim or dismiss (and not be offered again). A theme that matches an existing tag offers that tag instead of a new one.
  - *Matching by meaning* would likely serve both much better than shared words. Capsule has no embeddings yet (`context.db` holds only book text), so this means computing them for every highlight on the Mac during deploy and uploading them, with a model that handles Hungarian and English. They would be the same ones the two "by meaning" ideas need (related highlights, and what is on your mind). Embeddings can group passages but not name a group: names would come from an LLM (costs money and sends highlights to a provider; store the result so it isn't asked again) or be typed by you.

### Voice mode
- **Listen to highlights, mainly in the car.** Reads random or due highlights, one book, one tag or a review, pauses, and takes actions: repeat, reread from given words or the last sentence, slower, next, stop, favorite, mark as read, archive (confirmed first; the others can be undone instead). (E5, V high)
  - **It must work in the background:** Waze stays in the foreground on the same phone, muted. A page that uses the browser's own speech reading and recognition is therefore not enough.
  - *Audio files and Siri.* Audio made on the Mac during deploy, played by the page, with next and previous on the car's buttons, and other actions as Siri Shortcuts that act on the highlight now playing (needs a way for a Shortcut to post without the page's CSRF token). No always-listening mic. It is the page open in Safari, left playing while you switch to Waze.
    - Siri needn't know which highlight: the page tells the server which one is playing, the Shortcut acts on "the current one", and the reply names it by its first words. A command in the first few seconds of a highlight means the one before, and a pause between highlights helps. The Shortcut asks before archiving.
  - *A native iOS app.* The most likely way to get the back-and-forth conversation in the background; much more work, and needs Apple signing.
  - Test first, on the phone and in the car: whether audio keeps playing behind Waze and with the screen locked, whether the page can move on to the next highlight and report it from the background, whether the car buttons reach it, and whether a Siri Shortcut runs and the audio resumes afterwards.
  - Ideas to add later: a just-listen mode, the surrounding passage on request, which book it is, related highlights, tags and dictated notes, a list of what was heard. Spoken Hungarian may not be recognized, so commands in English.
  - The server only serves text or files and records actions, so the 256 MB machine is enough; speech recognition can't run on it.

### Reviewing
- **Show me less (or more) of a book**: a per-book weight on random picks and the digest. (E2, V mid)
- **Pairs**: two highlights from different books side by side, with a box for what connects them, saved as a note. (E3, V mid)
- **Dated reflections** on a highlight, so you can see how your reading of it changed. (E3, V low)
- feature to surface highlights / books relevant to my current life. how will the app know about my current life goals / problems to solve? open to ideas on how to tackle this. pls give different approahes, with cons and pros.
  - *You write what is on your mind, matched by words.* A text box, matched as related highlights are. Free, private, and quick to build; misses anything said in other words, and you have to keep it up to date. (E2)
  - *The same, matched by meaning.* Embeddings computed on the Mac during deploy and uploaded like `context.db`, so page views cost nothing. Finds paraphrases, and also improves related highlights; needs a model that handles both Hungarian and English, and a new build step. (E4)
  - *An LLM picks.* Once a week, send your text and a shortlist, and store the picks with a reason for each. Best at metaphors and sideways links, which the related-highlights item below also asks for; costs money per run and sends your highlights to a provider. (E4)
  - *Guess from what you do.* Lean toward the tags and books of recent favorites and new highlights. Nothing to write; it narrows toward what you already read. (E2)
  - Suggested order: the text box first, to see whether the feature is used at all, then embeddings.
