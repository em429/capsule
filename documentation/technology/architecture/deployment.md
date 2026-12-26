# Deployment (Fly.io)

The repo is set up to run on [Fly.io](https://fly.io) with a persistent volume for the database and state file.

- `fly.toml` defines the app (`capsul`, region `fra`), a volume (`capsul_data`) mounted at `/data`, and the paths for the database and state file.
- The app runs on one always-on 256 MB machine, so it can send the daily notification.
- `deploy.sh` also extracts the [book text](../../product/description/highlights.md#highlights-in-context) from the same library and works out the [related highlights](../../product/description/highlights.md#related-highlights), and uploads `context.db` and `related.db` when they differ (checked and swapped like `metadata.db`, below, but not compressed).
- Before the snapshot, `deploy.sh` deletes highlights purged from the trash from your library with Calibre's API, after copying `metadata.db` to `data/backups/`.
- `deploy.sh` starts the Fly machine if it is stopped, takes a consistent snapshot of your local `metadata.db` with SQLite's `.backup`, and uploads it, compressed, to the volume only when the volume's copy differs (compared by SHA-256). The image is built while the backup and upload run, and the upload finishes before the image is released, because replacing the machine would cut it off, and the swap happens only after the uploaded file's hash checks out. It takes your library's `metadata.db` from `git config capsule.calibredb` (see "Deploy on push"), so `./deploy.sh` is enough; `CALIBRE_DB=/path/to/metadata.db ./deploy.sh` overrides it for one run.
- `deploy.sh` [backs up](#backups) the files that exist only on the volume before it deploys.
- Set the session key once with `fly secrets set SECRET_KEY=...`. Secrets persist across deploys.
- Set the login password with `fly secrets set AUTH_PASSWORD=...`. Until it is set, the app refuses every request.
- The Docker image builds the Tailwind CSS in its own stage and serves the app with gunicorn (1 worker, 4 threads).

## Backups

Favorites, tags, archived flags, read history (`state.json`), freeform highlights and notes written in Capsule (`freeform.db`), notification settings (`push.json`), past digests (`digests.json`) and the settings page's choices (`settings.json`) exist only on the Fly volume. `deploy.sh` copies them into `data/backups/` before it deploys. To do it at any other time:

```bash
venv/bin/python -m tools.backup
```

A dated copy is added only when a file has changed, and the newest 30 of each are kept. If a backup fails, the deploy goes ahead and ends with a warning. `data/` is not in git, so these copies are only on this computer.

To restore one (this replaces everything changed since that copy was made):

```bash
fly ssh console --user capsule -C "sh -c 'cat > /data/state.json.new'" < data/backups/state-YYYYMMDD-HHMMSS-ffffff.json
fly ssh console --user capsule -C "mv /data/state.json.new /data/state.json"
```

Do the same with `freeform.db` for the freeform highlights and notes.

## Deploy on push

With the `pre-push` hook on, `git push origin main` deploys. Turn it on once, in the main checkout, after `./dev.sh` has created the venv and npm packages:

```bash
git config core.hooksPath hooks
git config capsule.calibredb "$HOME/Calibre Library/metadata.db"
```

Before the commits are sent, the hook builds the CSS, runs the tests and runs `deploy.sh`. If any step fails, the push is cancelled. Merging deploys nothing, so you can merge several branches and release them with one push.

- It only acts on pushes to `main`. It cancels the push if there are uncommitted or untracked files (outside `.claude/`), if the commit being pushed isn't the one checked out, if the remote `main` has commits yours doesn't, or if you push from a worktree, because `deploy.sh` ships the files in the folder.
- A long deploy can outlast the connection to GitHub, so the push fails although the deploy worked. Push again: the hook remembers the deployed commit and doesn't deploy it twice.
- `git push` of `main` with no new commits syncs the library without deploying the app: it backs up, deletes purged highlights from Calibre, and uploads `metadata.db`, `context.db` and `related.db` if they changed. That runs `./deploy.sh --data-only`, which you can also run yourself.
- `git push --no-verify` pushes without deploying. `CALIBRE_DB` overrides the configured library for one push.

## Rules for the container

- **Requests share one process.** gunicorn runs one worker with four threads, so anything kept in memory between requests must be safe to read and replace from several threads (the related-words index is swapped in one assignment). JSON file writes go through `_locked_update`, whose `flock` holds between threads too.
- **The Fly machine is always on.** The daily push is sent from a thread inside the app, so don't turn `auto_stop_machines` back on.
- **The deployed app isn't root.** `docker-entrypoint.sh` gives `/data` to the user `capsule` on each start, then runs gunicorn as that user. `fly ssh console` still connects as root: pass `--user capsule` to a command that writes a file the app changes (JSON files are written 0600).
- **Docker copies only what the app needs.** The Dockerfile's runtime stage copies `app/`, `config.py` and `docker-entrypoint.sh` (plus the built CSS and the Python venv) and nothing else. If an edit adds a top-level file or folder the app reads at runtime, add it to that `COPY` in the same change, or the deployed image will be missing it.

## Related

- [Configuration](configuration.md)
- [Security standard](../standards/security.md)
