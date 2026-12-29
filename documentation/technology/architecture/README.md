# Architecture: Capsule

## Overview

Capsule is a single-user **Flask** app that reads highlights and notes from a **Calibre** library's `metadata.db` and resurfaces them. It runs locally and on **Fly.io**.

## Context

The library lives on the owner's machine and the server is small (256 MB). So the server never writes to the library, can't read book files and runs no model: book text and meaning matches are worked out on the library machine and uploaded as files.

## Architecture

```
  library machine                              Fly.io machine (gunicorn: 1 worker, 4 threads)
  ----------------                             -----------------------------------------
  Calibre metadata.db --- deploy.sh snapshot --> metadata.db  (read-only) --+
  book files --- tools/extract_context.py -----> context.db                 |
  metadata.db -- tools/embed_related.py -------> related.db                 +--> Flask app --HTTPS--> browser / PWA
                                                 freeform.db  (app writes) -+        |                iOS Shortcut
  data/backups/ <---------- tools/backup.py ---- freeform.db and the JSON files      +--Web Push----> phone
  Calibre library <-------- delete_from_calibre - highlights purged from the trash
```

### Walkthrough

A highlight made in **Calibre's viewer** lands in `metadata.db`. Pushing `main` runs the **pre-push hook**, then `deploy.sh`, which deletes purged highlights from the library, snapshots the database, rebuilds **`context.db`** and **`related.db`** and uploads what changed. The app opens the Calibre database read-only and, in **temp views**, unions in **freeform highlights** from `freeform.db`. Favorites, read marks, archive flags and tags live in a **JSON state file**; notes written in Capsule and the trash live in `freeform.db` ([data and state](data-and-state.md)). Nothing of the user's is written to the Calibre database. Routes in `app/routes/` call queries in `app/models/` and render **Jinja** templates; plain JavaScript and a **service worker** do the rest.

## Technology Choices

| Technology | Rationale |
|-----------|-----------|
| Flask, Jinja, server-rendered pages | Small personal app, no API consumers beyond an iOS Shortcut |
| SQLite without an ORM | Calibre's database is already SQLite |
| JSON files for user state | Keeps the app from writing to the library |
| Tailwind, vanilla JS | No bundler to maintain |
| Python `unittest` | Standard library, no test dependency |

## Documents

- [Code layout](code-layout.md): what each file and folder is for
- [Data and state](data-and-state.md): where each kind of data lives
- [Views and behaviour](views-and-behaviour.md): focused view, review, filters, cards, offline
- [Search, related highlights and context](search-related-context.md)
- [iPhone widgets](iphone-widgets.md): how the favorites widget works, making another
- [Deployment](deployment.md): Fly.io, backups, deploy on push, the container
- [Configuration](configuration.md): environment variables
