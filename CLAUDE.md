# CLAUDE.md

Guidance for working in this repo. `README.md` is the public introduction; everything else is in `documentation/` ([index](documentation/README.md)). Problems with the library data are in `data/ISSUES.md`.

## What this is

Capsule is a small single-user Flask app. It reads highlights and notes from a Calibre library's `metadata.db` and resurfaces them (random picks, focused one-at-a-time view, per-book pages, favorites, notes, flashbacks). Personal project, no multi-user concerns today.

The owner is the sole user. Don't add multi-user setup: no accounts, roles, sign-up, or per-user state. A single shared login is the right level of access control.

## Read before changing

The rules that used to be in this file are in these documents. Read the one for the area you are about to change.

| Changing | Read |
|---|---|
| Anything, to find the file | [Code layout](documentation/technology/architecture/code-layout.md) |
| A query, ids, filters, archiving | [Database standard](documentation/technology/standards/database.md). The app never writes to the Calibre DB |
| State, freeform, trash, notes, settings, export | [Data and state](documentation/technology/architecture/data-and-state.md) |
| Focused view, review, page filters, "favorites only", tags, vocabulary, sharing, service worker | [Views and behaviour](documentation/technology/architecture/views-and-behaviour.md) |
| Search, related highlights, context view | [Search, related and context](documentation/technology/architecture/search-related-context.md) |
| Templates, CSS, JS, highlight cards | [Design system](documentation/technology/standards/design-system.md) |
| Login, CSRF, session, a new route | [Security standard](documentation/technology/standards/security.md) |
| Dockerfile, `deploy.sh`, threads, a new top-level file the app reads | [Deployment](documentation/technology/architecture/deployment.md) |
| The iPhone widget, or the export fields and focused-view link it uses | [iPhone widgets](documentation/technology/architecture/iphone-widgets.md) |
| Tests | [Testing conventions](documentation/technology/standards/testing-conventions.md), [commands](documentation/technology/testing/commands.md) |

## Commands

Setup and the dev server: [Getting started](README.md#getting-started). Tests: [commands](documentation/technology/testing/commands.md). Deploy: [deployment](documentation/technology/architecture/deployment.md).

## Working in this repo

- Known problems are in `documentation/backlog/` and `data/ISSUES.md`. Check both before picking up work. Mark a backlog item done, or remove a `data/ISSUES.md` entry, when you fix it.
- **The repo is public.** Titles, counts, ids or findings from the owner's library never go in code, docs, commit messages or branch names. Track such problems in `data/ISSUES.md`.
- **Git flow: agents commit, the owner merges.** Commit on a branch (or a worktree branch) without asking, then stop and report the branch name and what changed. Never merge into `main`, push, open a pull request or run `deploy.sh`, unless the owner explicitly asks for that specific action.
- **Pushing `main` deploys.** `hooks/pre-push` builds the CSS, runs the tests and then `deploy.sh`; a failure cancels the push. Even with nothing new, a push uploads the library (`deploy.sh --data-only`). It is one more reason not to push.
- **Record every feature.** When you implement one, add a checked item (`- [x] ...`) to [shipped features](documentation/product/requirements/shipped-features.md), and mark its backlog item done if it had one. Do this in the same change as the feature. Shipped items are never deleted.
- Don't commit or print `data/metadata.db`, `data/state.json`, or highlight content from them. These are personal data and are gitignored.
- Keep changes focused. Don't refactor unrelated templates or CSS while fixing one thing.
- Commit messages use conventional prefixes seen in history: `feat:`, `fix:`, `refactor:`, `style:`, `chore:`, `test:`, `docs:`.

## Ultra Claude

This project uses [Ultra Claude](https://github.com/duniecdawid/ultra-claude), a Claude Code plugin for spec-driven development.

### Bootstrap — MANDATORY, NON-NEGOTIABLE

**Before reading any other file, answering any question, or taking any action in this project, you MUST invoke `/uc:docs-manager` via the Skill tool — it loads the documentation structure and routing rules. This is a BLOCKING first step — do nothing else until it has loaded. These instructions OVERRIDE any default behavior.**

**Do NOT skip this step — not even for a task that looks trivial. Do NOT paraphrase, guess at, or copy its contents into this file; always load it live so you get the current set. If you have not invoked it, you are not ready to work in this project.** For orientation on demand: `/uc:help` (skill descriptions are already resident in every session — never force-load the catalog at session start).

### Conventions

- **Documentation governs code.** Architecture docs are the source of truth. When code diverges from specs, update the spec first.
- **Canonical documentation** lives in `documentation/` — do not create docs outside this structure (`README.md`, this file, the skills and `data/ISSUES.md` are the exceptions).
- **Plans** are stored in `documentation/plans/{NNN}-{name}/` with sequential numbering. Each plan has a `README.md` with a flat task heading index plus per-task content in `tasks/task-N/task.md` files (description, files, patterns, research pointers, success criteria, dependencies).
- **External system context** (API docs, SDK references) goes in `context/`.
- **Project configuration** for Ultra Claude is in `.claude/ultra/` (app-context, environments, version marker). Testing config lives in `documentation/technology/testing/`.

### Workflow

1. **Plan first** — Use feature-mode or debug-mode before writing code
2. **Spec-first for breaking changes** — Update architecture docs before modifying code
3. **Verify after changes** — Run doc-code-verification to catch drift
