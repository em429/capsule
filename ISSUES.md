# Issues and roadmap

The single tracker for open problems, bugs, and the feature roadmap. When you fix an item, delete it here. Git history keeps the record.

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
- [ ] import highlights from Readwise. write a one time use tool that matches each book to a calibre item (do this as a manual step for each book), and add the highlights to the calibre DB. this should be a shell tool. provide a special case when the book is not in calibre: use should be able to set a the book manually. this should probably be not stored in the calibre db, but in a separate "freeform highlights" database. make a separate page called 'freeform' where only these highlights are show, and new ones can be added, with title, and a type: physical book or 'recorded item' or smth better name, This is for recording highlights from physical books, or just recording things i want to remember into categories.
- [ ] after the above is done, change the books page to include physical books in the books section, and add the 'other items' section. not under it, but books should become a button (text is good, but fade out the inactive one) and have the 'other items' show up right next to it. when each is clicked it changes the view to only show those. other items should just show the categories, with the number of highlights and the 'focus' link, just as with books.

## Feature ideas

- **Share a highlight as an image card**, for passing a good passage to someone else from your phone.
- **Daily digest.** Send three highlights by email or push notification each morning.
- **Installable on your phone.** Add a web app manifest and icons so Capsule can be added to the home screen.
- **Filters on the books page.** Currently the book list and its counts ignore the read and favorite filters. Applying them would show only books with matching highlights.
