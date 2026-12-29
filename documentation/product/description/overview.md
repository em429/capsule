# Product: Capsule for Calibre

Capsule is a webapp for encountering book highlights from the past. It can also help you review books deliberately.

Its purpose is to aid recall and facilitate serendipity.

I built Capsule because I wasn't reviewing any of my (4500+) highlights in my Calibre library. There are lots of great insights, ideas, and food for thought, mostly being slowly forgotten.

The best way to use Capsule is to run it 24/7 on a server and open it on your phone whenever you have a few minutes. It's a good alternative to news, social media, and the like.

## Features

- The front page shows 3 random annotations (the number is a setting, as are the other counts below).
- The books page lists every book with highlights, a "flashback in time" section, and recently annotated books.
- Focused mode shows one annotation at a time, alone or in the surrounding text of its book. It can be limited to a single book, which it steps through from start to end. Coming back to a book opens it where you stopped stepping through it; opening a single highlight from elsewhere doesn't move that place.
- Under the focused view, see up to three related passages from other books, [matched by meaning](highlights.md#related-highlights), across languages too. Where one shares unusual words with the highlight on screen, they are named, and each has its own color in the passage, in that list and in the highlight on screen. A word counts as unusual when at most 1% of your highlights have it (or five highlights, in a small library).
- Each book has its own page with all of its highlights, in the order you made them or by position in the book under chapter headings. Highlights without a position (imported ones) are listed last.
- Favorite highlights, and view them on a favorites page.
- Archive highlights you no longer want to see. They are hidden from lists, random picks, stats totals and the digest; the archived page shows them and restores them. Exports still include them. The stats page shows how many there are.
- Tag highlights with **edit tags** in a card's ⋯ menu (several at once, separated by commas). Each tag has its own page that gathers its passages from all your books, and the **tags** page, under "more", lists them. A tag's page can also rename it on every highlight (renaming onto another tag merges the two, after asking) or delete it, after saying how many highlights lose it. Tags ignore case and accents, and are kept in the state file.
- The `vocabulary` tag is for words you want to look up, not reread. They stay on book pages and the other lists but are not resurfaced ([which views keep them](../../technology/architecture/views-and-behaviour.md#filtering-tags-and-vocabulary)). Reviewing a tag, or a book that has only such words, includes them. The stats page counts them on their own. Anything saved to the freeform collection "Vocabulary" gets the tag.
- Show notes attached to highlights, and browse all highlights that have notes.
- Add, edit or remove a highlight's note from its ⋯ menu. Capsule keeps these itself and never writes them to Calibre. If the note is later changed to something else in Calibre, Calibre's is shown, with a warning and a button to see Capsule's.
- Copy a highlight from its ⋯ menu: the passage, then its author and book title, without notes.
- Share a highlight as an image: the passage with its book and author, light or dark (it starts in your device's theme). Notes are left out. Send it from the phone's share sheet (needs HTTPS) or save it. Notes, copying, sharing, archiving, opening in Calibre and editing freeform highlights are in each card's ⋯ menu.
- Search highlights and notes, and filter the book list. Both ignore case and accents, so `orkeny` finds `Örkény`. The search page's book field takes a whole title, or part of a title or author name, which searches every book that has it. Its suggestions, and those of the title and tag fields, ignore accents too.
- Tap a highlight to read it in the surrounding text of its book, on any device. See [Highlights in context](highlights.md#highlights-in-context).
- Mark highlights as read. The front page, book pages, notes and search can be filtered by read / unread and favorite / non-favorite; a filter is part of that page's address and doesn't follow you to other pages.
- **Favorites only** (the star in the navigation bar) narrows the lists, random picks and review sessions to favorites until you turn it off; entering focused view turns it off ([which views it narrows](../../technology/architecture/views-and-behaviour.md#filtering-tags-and-vocabulary)).
- A read mark can be undone for ten seconds. Every read time is logged, and pages show how long ago the last one was.
- Open a highlight in the Calibre viewer at the exact location. This uses the `calibre://` link scheme, so it only works on a device with Calibre installed.
- Review due highlights one at a time: **Start review session** on the due page draws up to ten (the number is on the settings page), weighted like the random picks, with **read, next**, skip and a count. The session follows **favorites only**, and lives in the page address, so reloading keeps the same set.
- Review one book or tag from its page: **Review N due** draws rounds of that size from it, and **Review all** goes through every highlight it has, due ones first, whether or not any are due.
- In focused view and review sessions, swipe left or right to move on a phone. On a computer the arrow keys move, and **f** favorites, **r** marks as read and **a** archives.
- The stats page shows your current streak and a calendar of the days you read over the last 26 weeks.
- Optional daily digest: three highlights per day at `/digest/today`, with a morning push notification (or an iOS Shortcut). See [Daily digest](digest.md).
- Optional iPhone widget: a random favorite on the Home Screen, a new one every two hours. See [iPhone widget](widget.md).

## Related

- [Highlights, context and related passages](highlights.md)
- [Daily digest](digest.md)
- [Shipped features](../requirements/shipped-features.md)
- [Architecture](../../technology/architecture/README.md)
