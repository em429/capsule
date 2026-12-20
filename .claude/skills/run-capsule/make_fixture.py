"""Write a small Calibre-shaped metadata.db for driving the app.

Usage: venv/bin/python .claude/skills/run-capsule/make_fixture.py <path-to-new-db>

Reuses the fixture builder from tests/test_app.py so the browser run and the
unit tests share one definition of the sample library.
"""
import os
import sys

repo = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", ".."))
sys.path.insert(0, repo)

from tests.test_app import create_database  # noqa: E402

if __name__ == "__main__":
    create_database(sys.argv[1])
    print(f"fixture library written to {sys.argv[1]}")
