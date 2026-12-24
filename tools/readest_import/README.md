# Calibre highlights → Readest

A one-time import: copies the highlights (with notes and colours) in a Calibre
library onto the same books in your Readest account, so they sync to every
device. Books that aren't in Readest are left alone, and nothing is written to
the Calibre library.

Needs Node 20 or later and the `sqlite3` command.

    npm install

## Token

Sign in at web.readest.com, open the browser's developer tools, and copy the
value of `token` from local storage (not `sb-readest-auth-token`, which also
holds a refresh token). It expires after about two days.

    export READEST_TOKEN=...    # or: --token-file path

## Run

    node import.mjs                  # dry run: nothing is sent
    node import.mjs --only "title"   # one book (part of its title, or its Calibre id)
    node import.mjs --send           # send
    node import.mjs --undo           # delete again what --send added

`--library <folder>` defaults to the folder of `git config capsule.calibredb`.
`--work <folder>` (default `~/.cache/readest-import`) holds downloaded books,
`report.txt` with what needs checking by hand, and `sent.json`, which `--undo`
reads.

Running `--send` again adds nothing twice and doesn't overwrite or bring back
highlights you have since edited or deleted in Readest.

## How highlights are placed

Readest keeps a position (an EPUB CFI) for each highlight. The tool opens each
book with the same code Readest uses, finds the highlighted text, and writes the
position of what it found. Calibre's own position only chooses between several
copies of the same words. The report names how each was matched:

- `exact`: same text, ignoring spacing, hyphens and quote styles
- `letters`: same letters; punctuation or footnote numbers differ
- `ends`: the beginning and end match, something in the middle differs
- `pieces`, `partly`: the sentences were found separately; all of them, or some

It uses Readest's sync interface, which isn't published and may change.

    npm test
