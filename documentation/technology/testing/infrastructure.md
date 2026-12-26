# Testing: Infrastructure

> Created: 2026-12-26
> Status: Active
> Applies to: the whole app

## Fixtures and stand-ins

- Each `CapsuleTestCase` class gets a temp directory with a Calibre-shaped SQLite database and temp state, digest, freeform, push and settings files.
- No containers or services. Shell scripts are tested with fake commands on `PATH` or in throwaway repos (`test_backup.py`, `test_pre_push.py`, `test_entrypoint.py`).
- Some tests skip when an optional dependency is missing: Calibre (`test_delete_calibre.py`), numpy (`test_embed_related.py`), PyMuPDF (`test_pdf_to_epub.py`).
- The browser smoke writes its fixture library, server log and screenshots to `.claude/skills/run-capsule/.run/`, on a free port.

## Related

- [Testing conventions](../standards/testing-conventions.md)
