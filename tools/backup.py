"""Copy the files that exist only on the Fly volume into data/backups/.

    python3 -m tools.backup

state.json holds favorites, tags, archive flags and read history; freeform.db holds the
highlights added in the app and the notes written there; push.json the key and devices for
notifications; digests.json which highlights each day's digest picked; settings.json what the
settings page saved. Each run that finds a changed file adds a dated copy, and the newest KEEP of each are kept. deploy.sh runs this before it deploys.
"""
import argparse
import hashlib
import re
import subprocess
import sys
import tempfile
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent  # fly reads fly.toml from here
FILES = ("state.json", "freeform.db", "push.json", "digests.json", "settings.json")
KEEP = 30
REMOTE_PYTHON = "/app/.venv/bin/python"
TIMEOUT_SECONDS = 120

# Runs on the Fly machine, once for all the files: each `fly ssh console` takes about 2 s to
# connect. freeform.db is copied through SQLite, so a write in progress can't leave half a
# change in the copy. The JSON files are replaced by rename, so a plain copy of one is whole.
# Takes pairs of a file and where to copy it, and prints a line for each: the file's name,
# then the copy's SHA-256, MISSING, or ERROR and why.
SNAPSHOT = """
import hashlib, os, shutil, sqlite3, sys

def snapshot(source, copy):
    if not os.path.exists(source):
        return "MISSING"
    if os.path.exists(copy):
        os.remove(copy)
    if source.endswith(".db"):
        original = sqlite3.connect("file:" + source + "?mode=ro", uri=True)
        target = sqlite3.connect(copy)
        original.backup(target)
        target.close()
        original.close()
    else:
        shutil.copyfile(source, copy)
    with open(copy, "rb") as f:
        return hashlib.sha256(f.read()).hexdigest()

for source, copy in zip(sys.argv[1::2], sys.argv[2::2]):
    try:
        result = snapshot(source, copy)
    except Exception as error:
        result = "ERROR " + " ".join(str(error).split())
    print(os.path.basename(source), result, flush=True)
"""


class BackupError(Exception):
    pass


def _fly(*args, stdin=""):
    """Run a fly command and return its output. stdin is always given, so fly never
    reads the caller's (deploy.sh runs inside a git hook)."""
    try:
        result = subprocess.run(
            ["fly", *args], cwd=ROOT, input=stdin, capture_output=True, text=True,
            timeout=TIMEOUT_SECONDS,
        )
    except (OSError, subprocess.TimeoutExpired) as error:
        raise BackupError(str(error)) from error
    if result.returncode != 0:
        raise BackupError(result.stderr.strip() or f"fly exited with {result.returncode}")
    return result.stdout


def _sha256(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _copies(dest, name):
    """The stored copies of one file, oldest first (the names sort by date)."""
    path = Path(name)
    return sorted(dest.glob(f"{path.stem}-*{path.suffix}"))


def newest_copy(dest, name):
    """The latest stored copy of one file, or None."""
    return next(reversed(_copies(dest, name)), None)


def _remote_copy(name):
    return f"/tmp/capsule-backup-{name}"


def snapshot():
    """Copy every file aside on the server. Returns the reply for each, by name."""
    pairs = " ".join(f"/data/{name} {_remote_copy(name)}" for name in FILES)
    reply = _fly("ssh", "console", "-C", f"{REMOTE_PYTHON} - {pairs}", stdin=SNAPSHOT)
    found = dict(line.strip().split(" ", 1) for line in reply.splitlines() if " " in line.strip())
    if not any(name in found for name in FILES):
        raise BackupError(f"unexpected reply from the server: {reply.strip()!r}")
    return found


def remove_snapshots():
    copies = " ".join(_remote_copy(name) for name in FILES)
    try:
        _fly("ssh", "console", "-C", f"rm -f {copies}")
    except BackupError as error:
        print(f"Could not remove the copies in /tmp on the server: {error}", file=sys.stderr)


def backup_file(name, reply, dest):
    """Store the copy of one file in dest, given the server's reply for it. Returns a
    line saying what happened."""
    if reply == "MISSING":
        return f"{name}: not on the server yet, nothing to back up"
    if not re.fullmatch(r"[0-9a-f]{64}", reply or ""):
        raise BackupError(f"the server could not copy it: {reply or 'no reply'}")

    newest = newest_copy(dest, name)
    if newest and _sha256(newest) == reply:
        return f"{name}: unchanged since {newest.name}"
    # Download elsewhere first, so a cut-off transfer never looks like a backup.
    with tempfile.TemporaryDirectory(dir=dest) as workdir:
        download = Path(workdir) / name
        _fly("ssh", "sftp", "get", _remote_copy(name), str(download))
        if not download.exists() or _sha256(download) != reply:
            raise BackupError("the download doesn't match the file on the server")
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S-%f")
        target = dest / f"{download.stem}-{stamp}{download.suffix}"
        download.replace(target)

    for old in _copies(dest, name)[:-KEEP]:
        old.unlink()
    return f"{name}: saved as {target}"


def main(argv=None):
    parser = argparse.ArgumentParser(description="Back up the files that exist only on Fly.")
    parser.add_argument("--out", type=Path, default=ROOT / "data" / "backups",
                        help="folder for the copies (default: data/backups)")
    dest = parser.parse_args(argv).out.resolve()
    dest.mkdir(parents=True, exist_ok=True)

    try:
        replies = snapshot()
    except BackupError as error:
        for name in FILES:
            print(f"{name}: not backed up: {error}", file=sys.stderr)
        return 1

    status = 0
    try:
        for name in FILES:
            try:
                print(backup_file(name, replies.get(name), dest))
            except BackupError as error:
                print(f"{name}: not backed up: {error}", file=sys.stderr)
                status = 1
    finally:
        remove_snapshots()
    return status


if __name__ == "__main__":
    sys.exit(main())
