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

# Runs on the Fly machine. freeform.db is copied through SQLite, so a write in progress
# can't leave half a change in the copy. The JSON files are replaced by rename, so a plain
# copy of one is whole. Prints the copy's SHA-256.
SNAPSHOT = """
import hashlib, os, shutil, sqlite3, sys

source, copy = sys.argv[1:]
if not os.path.exists(source):
    print("MISSING")
    sys.exit()
if os.path.exists(copy):
    os.remove(copy)
if source.endswith(".db"):
    original = sqlite3.connect("file:" + source + "?mode=ro", uri=True)
    snapshot = sqlite3.connect(copy)
    original.backup(snapshot)
    snapshot.close()
    original.close()
else:
    shutil.copyfile(source, copy)
with open(copy, "rb") as f:
    print(hashlib.sha256(f.read()).hexdigest())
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


def backup_file(name, dest):
    """Back up /data/<name> into dest. Returns a line saying what happened."""
    remote_copy = f"/tmp/capsule-backup-{name}"
    reply = _fly(
        "ssh", "console", "-C", f"{REMOTE_PYTHON} - /data/{name} {remote_copy}", stdin=SNAPSHOT
    )
    if "MISSING" in reply.split():
        return f"{name}: not on the server yet, nothing to back up"
    found = re.search(r"\b[0-9a-f]{64}\b", reply)
    if not found:
        raise BackupError(f"unexpected reply from the server: {reply.strip()!r}")
    remote_sha = found[0]

    try:
        newest = next(reversed(_copies(dest, name)), None)
        if newest and _sha256(newest) == remote_sha:
            return f"{name}: unchanged since {newest.name}"
        # Download elsewhere first, so a cut-off transfer never looks like a backup.
        with tempfile.TemporaryDirectory(dir=dest) as workdir:
            download = Path(workdir) / name
            _fly("ssh", "sftp", "get", remote_copy, str(download))
            if not download.exists() or _sha256(download) != remote_sha:
                raise BackupError("the download doesn't match the file on the server")
            stamp = datetime.now().strftime("%Y%m%d-%H%M%S-%f")
            target = dest / f"{download.stem}-{stamp}{download.suffix}"
            download.replace(target)
    finally:
        try:
            _fly("ssh", "console", "-C", f"rm -f {remote_copy}")
        except BackupError as error:
            print(f"{name}: could not remove {remote_copy} on the server: {error}", file=sys.stderr)

    for old in _copies(dest, name)[:-KEEP]:
        old.unlink()
    return f"{name}: saved as {target}"


def main(argv=None):
    parser = argparse.ArgumentParser(description="Back up the files that exist only on Fly.")
    parser.add_argument("--out", type=Path, default=ROOT / "data" / "backups",
                        help="folder for the copies (default: data/backups)")
    dest = parser.parse_args(argv).out.resolve()
    dest.mkdir(parents=True, exist_ok=True)

    status = 0
    for name in FILES:
        try:
            print(backup_file(name, dest))
        except BackupError as error:
            print(f"{name}: not backed up: {error}", file=sys.stderr)
            status = 1
    return status


if __name__ == "__main__":
    sys.exit(main())
