# Highlights: settings, export, freeform, context, related

## Settings

The **settings** page, under "more", sets the theme (the device's, light or dark), the text size of highlights, how many highlights the front page, a review session and the daily digest hold, how many related highlights focused view shows (0 turns them off), the time of the daily notification, and how much text the context view shows. The choices are saved on the server, so they apply on every device.

## Export

The **settings** page, under "more", downloads every highlight as Markdown or JSON, with its notes, tags and favorite mark. A book page and a tag page have the same two links for their own highlights. Archived highlights are included and marked, the trash is left out, and filters and "favorites only" don't apply.

## Freeform highlights

The **freeform** page records things that aren't in your Calibre library: passages from books Calibre doesn't have, or anything else, grouped by category. They are stored in `FREEFORM_DB` (default `data/freeform.db`, `/data/freeform.db` on Fly). They show up everywhere other highlights do, and the books page lists them under **Books** or **Other items**. Every highlight, from Calibre or freeform, has **delete** in its ⋯ menu, which asks and then moves it to the trash. The **trash** page, under "more", can restore it with its favorite, tags and read data, or delete it permanently along with them; one button deletes everything trashed more than 30 days ago, after saying how many highlights and books that is. Nothing leaves the trash by itself. (Archiving only hides a highlight.)

A Calibre highlight stays in your library while it is in the trash. Deleting it permanently hides it at once, and the next deploy deletes it from the library with Calibre's own API, after copying `metadata.db` to `data/backups/`. Close Calibre and its viewer for that deploy, or the highlights wait for a later one.

On Fly that file is the only copy of what you add there; see [Backups](../../technology/architecture/deployment.md#backups).

## Capture from the share sheet (iPhone)

A Shortcut can send selected text to the freeform form, so you only add a title and tap **Add**.

1. In the **Shortcuts** app, create a shortcut named **Add to Capsule**.
2. Open its details (the ⓘ button) and turn on **Show in Share Sheet**. Under **Share Sheet Types**, leave only **Text**.
3. Add a **URL Encode** action. Its input is **Shortcut Input**.
4. Add a **Text** action containing `https://capsul.fly.dev/freeform#kind=other&text=` followed by the **URL Encoded Text** result.
5. Add an **Open URLs** action with that Text as its input.

Select a passage, tap **Share**, and pick **Add to Capsule**. The form opens in Safari, which asks you to log in the first time (the home-screen app's login isn't shared with it).

The link takes `kind` (`book` or `other`), `title`, `notes`, `tags` (comma-separated) and `text`, all after a `#`, so the passage is never sent in the address and has no length limit on the way in. `text` must come last: everything after `text=` is the passage. For a shortcut that always files under one category, add `title=Quotes&` before `text=`. Nothing is saved until you tap **Add**.

## Highlights in context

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

## Related highlights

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

## Related

- [Overview](overview.md)
- [Search, related and context internals](../../technology/architecture/search-related-context.md)
