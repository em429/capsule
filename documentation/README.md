# Capsule

Capsule is a webapp for encountering book highlights from the past, and for reviewing them deliberately. It reads highlights and notes from a Calibre library and resurfaces them to aid recall and facilitate serendipity. It is a small single-user Flask app, meant to run all the time on a server and be opened on a phone. It never writes to the library.

## Product
- [Overview](product/description/overview.md) — Purpose and feature list
- [Highlights](product/description/highlights.md) — Settings, export, freeform, context view and related passages
- [Daily digest](product/description/digest.md) — Digest, push notifications and the iOS Shortcut
- [iPhone widget](product/description/widget.md) — A random favorite on the Home Screen
- [PDF to EPUB](product/description/pdf-to-epub.md) — Converting a PDF and moving its Readest highlights
- [Shipped features](product/requirements/shipped-features.md) — The record of what shipped

## Technology

### Architecture
- [Architecture](technology/architecture/README.md) — Components and data flow
- [Code layout](technology/architecture/code-layout.md) — What each file is for
- [Data and state](technology/architecture/data-and-state.md) — Where data lives
- [Views and behaviour](technology/architecture/views-and-behaviour.md) — Focused view, review, filters, offline
- [Search, related and context](technology/architecture/search-related-context.md) — Matching and indexes
- [iPhone widgets](technology/architecture/iphone-widgets.md) — How the favorites widget works, making another
- [Deployment](technology/architecture/deployment.md) — Fly.io, backups, deploy on push
- [Configuration](technology/architecture/configuration.md) — Environment variables

### Standards
- [Database](technology/standards/database.md) — Read-only library, ids, filters
- [Security](technology/standards/security.md) — Login, CSRF, private data
- [Design system](technology/standards/design-system.md) — Tailwind, macros, cards
- [Testing conventions](technology/standards/testing-conventions.md) — Fixtures and layout

### Testing
- [Strategy](technology/testing/README.md) — What is tested and how
- [Commands](technology/testing/commands.md) — Exact commands
- [Infrastructure](technology/testing/infrastructure.md) — Fixtures and stand-ins
- [Security](technology/testing/security.md) — Checks by area
- [Agent rules](technology/testing/agent-rules.md) — For tester agents
- [Final gate](technology/testing/final-gate.md) — Before calling a change done

## Backlog
- [Open bugs and ideas](backlog/README.md) — What is broken or not built yet
