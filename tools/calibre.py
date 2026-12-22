"""What the tools need to reach the Calibre library on this machine."""
import shutil
import sqlite3
import subprocess
import sys
from contextlib import closing
from pathlib import Path

CALIBRE_DEBUG = "/Applications/calibre.app/Contents/MacOS/calibre-debug"


def library_db(library):
    path = Path(library).expanduser()
    return path if path.name == "metadata.db" else path / "metadata.db"


def open_read_only(path):
    if not path.is_file():
        sys.exit(f"No Calibre database at {path}")
    return closing(sqlite3.connect(f"{path.resolve().as_uri()}?mode=ro", uri=True))


def calibre_is_running():
    if not shutil.which("pgrep"):
        return False
    return subprocess.run(["pgrep", "-x", "calibre|ebook-viewer|calibre-server"],
                          stdout=subprocess.DEVNULL).returncode == 0
