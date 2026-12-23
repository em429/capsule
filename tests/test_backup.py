"""tools/backup.py and the step in deploy.sh that runs it.

`fly` is a stand-in on PATH: a folder plays the Fly machine's /data and /tmp.
"""
import contextlib
import hashlib
import io
import json
import os
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from app import app
from app.freeform import save_note_edit
from tools import backup

ROOT = Path(__file__).resolve().parent.parent

FAKE_FLY = """#!{python}
import hashlib, os, shlex, shutil, subprocess, sys

server = os.environ["FAKE_SERVER"]

def local(path):
    for top in ("/data", "/tmp"):
        if path.startswith(top + "/"):
            return server + path
    return path

args = sys.argv[1:]
if os.environ.get("FLY_LOG"):
    with open(os.environ["FLY_LOG"], "a") as f:
        f.write(" ".join(args) + "\\n")
if args[:2] == ["machine", "list"]:
    print("[]")
    sys.exit()
if args[:1] == ["deploy"]:
    sys.exit()
if os.environ.get("FLY_DOWN"):
    sys.exit("could not reach the machine")
if args[:2] == ["ssh", "console"]:
    command = shlex.split(args[args.index("-C") + 1])
    if command[0] == "sha256sum":
        status = 0
        for path in command[1:]:
            try:
                with open(local(path), "rb") as f:
                    print(hashlib.sha256(f.read()).hexdigest() + "  " + path)
            except FileNotFoundError:
                print("sha256sum: " + path + ": No such file or directory", file=sys.stderr)
                status = 1
        sys.exit(status)
    if command[:2] == ["sh", "-c"]:
        command[2] = command[2].replace("/data/", server + "/data/")
    command = [sys.executable if part == "/app/.venv/bin/python" else local(part) for part in command]
    print("Connecting to fdaa::3...", file=sys.stderr)
    sys.exit(subprocess.run(command).returncode)
if args[:3] == ["ssh", "sftp", "get"]:
    source, target = local(args[3]), args[4]
    if os.path.exists(target):
        sys.exit("refusing to overwrite " + target)
    with open(source, "rb") as f:
        data = f.read()
    if os.environ.get("CUT_DOWNLOAD"):
        data = data[: len(data) // 2]
    with open(target, "wb") as f:
        f.write(data)
    sys.exit()
sys.exit("unexpected fly call: " + " ".join(args))
"""


class TestBackup(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.server = self.tmp / "server"
        (self.server / "data").mkdir(parents=True)
        (self.server / "tmp").mkdir()
        self.dest = self.tmp / "backups"

        fly = self.tmp / "bin" / "fly"
        fly.parent.mkdir()
        fly.write_text(FAKE_FLY.replace("{python}", sys.executable))
        fly.chmod(0o755)
        patch = mock.patch.dict(os.environ, {
            "PATH": f"{fly.parent}{os.pathsep}{os.environ['PATH']}",
            "FAKE_SERVER": str(self.server),
        })
        patch.start()
        self.addCleanup(patch.stop)

    def put_state(self, state):
        (self.server / "data" / "state.json").write_text(json.dumps(state))

    def put_freeform(self, *texts):
        with contextlib.closing(sqlite3.connect(self.server / "data" / "freeform.db")) as conn, conn:
            conn.execute("CREATE TABLE IF NOT EXISTS highlights (text TEXT)")
            conn.executemany("INSERT INTO highlights VALUES (?)", [(t,) for t in texts])

    def run_backup(self):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            status = backup.main(["--out", str(self.dest)])
        return status, out.getvalue(), err.getvalue()

    def copies(self, pattern):
        return sorted(self.dest.glob(pattern))

    def test_copies_the_state_file_and_the_freeform_database(self):
        self.put_state({"hl-1": {"favorite": True}})
        self.put_freeform("from a paper book")

        status, _, err = self.run_backup()

        self.assertEqual(status, 0, err)
        [state] = self.copies("state-*.json")
        self.assertEqual(json.loads(state.read_text()), {"hl-1": {"favorite": True}})
        [freeform] = self.copies("freeform-*.db")
        with contextlib.closing(sqlite3.connect(freeform)) as conn:
            self.assertEqual(conn.execute("SELECT text FROM highlights").fetchall(),
                             [("from a paper book",)])
        self.assertEqual(list((self.server / "tmp").iterdir()), [], "snapshots left on the server")

    def test_copies_the_push_subscriptions_and_the_digests(self):
        push = {"vapid_private_key": "key", "subscriptions": {}}
        digests = {"2026-01-02": ["hl-1"]}
        (self.server / "data" / "push.json").write_text(json.dumps(push))
        (self.server / "data" / "digests.json").write_text(json.dumps(digests))

        status, _, err = self.run_backup()

        self.assertEqual(status, 0, err)
        [push_copy] = self.copies("push-*.json")
        self.assertEqual(json.loads(push_copy.read_text()), push)
        [digests_copy] = self.copies("digests-*.json")
        self.assertEqual(json.loads(digests_copy.read_text()), digests)

    def test_copies_the_settings(self):
        (self.server / "data" / "settings.json").write_text(json.dumps({"context_chars": 900}))

        status, _, err = self.run_backup()

        self.assertEqual(status, 0, err)
        [copy] = self.copies("settings-*.json")
        self.assertEqual(json.loads(copy.read_text()), {"context_chars": 900})

    def test_notes_written_in_the_app_are_in_the_copy(self):
        live = str(self.server / "data" / "freeform.db")
        with mock.patch.dict(app.config, FREEFORM_DB=live), app.app_context():
            save_note_edit("hl-1", "my note", "Calibre's note")

        status, _, err = self.run_backup()

        self.assertEqual(status, 0, err)
        [copy] = self.copies("freeform-*.db")
        with contextlib.closing(sqlite3.connect(copy)) as conn:
            self.assertEqual(conn.execute("SELECT annot_id, note FROM note_edits").fetchall(),
                             [("hl-1", "my note")])

    def test_an_unchanged_file_is_not_copied_again(self):
        self.put_state({"hl-1": {}})
        self.put_freeform("one")
        self.run_backup()

        status, out, _ = self.run_backup()

        self.assertEqual(status, 0)
        self.assertEqual(len(self.copies("state-*.json")), 1)
        self.assertEqual(len(self.copies("freeform-*.db")), 1)
        self.assertIn("unchanged", out)

    def test_a_changed_file_gets_a_new_copy_and_keeps_the_old_one(self):
        self.put_state({"hl-1": {}})
        self.run_backup()
        self.put_state({"hl-2": {}})

        self.run_backup()

        old, new = self.copies("state-*.json")
        self.assertEqual(json.loads(old.read_text()), {"hl-1": {}})
        self.assertEqual(json.loads(new.read_text()), {"hl-2": {}})

    def test_only_the_newest_copies_are_kept(self):
        with mock.patch.object(backup, "KEEP", 2):
            for number in range(3):
                self.put_state({"version": number})
                self.run_backup()

        self.assertEqual([json.loads(p.read_text())["version"] for p in self.copies("state-*.json")],
                         [1, 2])

    def test_a_file_not_on_the_server_yet_is_not_an_error(self):
        self.put_state({})

        status, out, err = self.run_backup()

        self.assertEqual(status, 0, err)
        self.assertEqual(self.copies("freeform-*.db"), [])
        self.assertIn("freeform.db: not on the server", out)

    def test_a_cut_off_download_is_discarded(self):
        self.put_state({"hl-1": {"favorite": True}})

        with mock.patch.dict(os.environ, {"CUT_DOWNLOAD": "1"}):
            status, _, err = self.run_backup()

        self.assertEqual(status, 1)
        self.assertEqual(list(self.dest.iterdir()), [])
        self.assertIn("state.json", err)

    def test_takes_one_call_to_snapshot_and_one_to_clean_up(self):
        self.put_state({})
        self.put_freeform("one")
        log = self.tmp / "fly.log"
        with mock.patch.dict(os.environ, {"FLY_LOG": str(log)}):
            self.run_backup()
            log.write_text("")
            status, _, err = self.run_backup()

        self.assertEqual(status, 0, err)
        calls = [line for line in log.read_text().splitlines() if line.startswith("ssh")]
        self.assertEqual(len(calls), 2, calls)
        self.assertEqual(list((self.server / "tmp").iterdir()), [])

    def test_a_file_that_cannot_be_copied_does_not_stop_the_others(self):
        self.put_state({"hl-1": {}})
        (self.server / "data" / "freeform.db").write_text("not a database " * 100)

        status, _, err = self.run_backup()

        self.assertEqual(status, 1)
        self.assertIn("freeform.db: not backed up", err)
        self.assertEqual(len(self.copies("state-*.json")), 1)

    def test_an_unreachable_server_is_reported(self):
        with mock.patch.dict(os.environ, {"FLY_DOWN": "1"}):
            status, _, err = self.run_backup()

        self.assertEqual(status, 1)
        self.assertIn("could not reach the machine", err)


class TestDeployRunsBackup(unittest.TestCase):
    """deploy.sh with fly, sqlite3 and python3 replaced by stubs that log what ran."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.log = self.tmp / "log"
        shutil.copy(ROOT / "deploy.sh", self.tmp / "deploy.sh")
        (self.tmp / "metadata.db").write_text("library")
        (self.tmp / "fly.toml").write_text("app = 'capsul'\n")
        subprocess.run(["git", "init", "-q", str(self.tmp)], check=True,
                       env=self.environment())
        self.stub("sqlite3", """
if [ -n "$BUILD_HANGS" ]; then
  tries=0
  until [ -s "$BUILD_HANGS" ] || [ $tries -ge 100 ]; do tries=$((tries + 1)); sleep 0.1; done
fi
echo snapshot >> "$LOG"; exit "${SQLITE_EXIT:-0}"
""")
        # sqlite3 leaves the snapshot empty, so the volume "already has" it and nothing is uploaded.
        empty_sha = hashlib.sha256(b"").hexdigest()
        self.stub("fly", f"""
echo "fly $*" >> "$LOG"
case "$*" in
  "machine list"*) echo "[]" ;;
  *sha256sum*) echo "{empty_sha}  /data/metadata.db" ;;
  "deploy --build-only"*)
    echo "building the image"
    if [ -n "$BUILD_WAITS_FOR" ]; then
      tries=0
      until grep -q "^$BUILD_WAITS_FOR" "$LOG"; do
        tries=$((tries + 1)); [ $tries -lt 100 ] || exit 1; sleep 0.1
      done
    fi
    if [ -n "$BUILD_HANGS" ]; then echo $$ > "$BUILD_HANGS"; exec sleep 30; fi
    exit "${{BUILD_EXIT:-0}}" ;;
esac
exit 0""")
        self.stub("python3", """
case "$*" in
  "-c "*) cat > /dev/null ;;
  "-m tools.backup"*) echo backup >> "$LOG"; exit "${BACKUP_EXIT:-0}" ;;
  "-m tools.delete_from_calibre"*) echo delete >> "$LOG"; exit "${DELETE_EXIT:-0}" ;;
esac
exit 0""")

    def stub(self, name, body):
        path = self.tmp / "bin" / name
        path.parent.mkdir(exist_ok=True)
        path.write_text("#!/bin/sh\n" + body + "\n")
        path.chmod(0o755)

    def environment(self):
        """This one without the caller's git setup or library."""
        env = {key: value for key, value in os.environ.items()
               if not key.startswith("GIT_") and key != "CALIBRE_DB"}
        return {**env, "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1"}

    def configure_library(self, path):
        subprocess.run(["git", "-C", str(self.tmp), "config", "capsule.calibredb", str(path)],
                       check=True, env=self.environment())

    def deploy(self, *args, **env):
        return subprocess.run(
            ["bash", str(self.tmp / "deploy.sh"), *args], capture_output=True, text=True,
            env={
                **self.environment(),
                "PATH": f"{self.tmp / 'bin'}{os.pathsep}{os.environ['PATH']}",
                "CALIBRE_DB": str(self.tmp / "metadata.db"),
                "CONTEXT_DB": str(self.tmp / "context.db"),
                "LOG": str(self.log),
                **env,
            },
        )

    def ran(self):
        return self.log.read_text().splitlines()

    def releases(self):
        return [line for line in self.ran() if line.startswith("fly deploy --image ")]

    def builds(self):
        return [line for line in self.ran() if line.startswith("fly deploy --build-only")]

    def test_releases_the_image_it_built_after_the_data_sync(self):
        result = self.deploy()

        self.assertEqual(result.returncode, 0, result.stderr)
        [build], [release] = self.builds(), self.releases()
        label = build.split("--image-label ")[1].split()[0]
        self.assertEqual(release, f"fly deploy --image registry.fly.io/capsul:{label}")
        self.assertIn("--push", build)
        ran = self.ran()
        synced = max(i for i, line in enumerate(ran) if "sha256sum" in line)
        self.assertLess(synced, ran.index(release))
        self.assertIn("building the image", result.stdout)

    def test_builds_while_the_backup_runs(self):
        # The build only succeeds if the backup runs before it has finished.
        result = self.deploy(BUILD_WAITS_FOR="backup")

        self.assertEqual(result.returncode, 0, result.stderr)

    def test_a_failed_build_still_syncs_the_data_and_releases_nothing(self):
        result = self.deploy(BUILD_EXIT="1")

        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(self.releases(), [])
        self.assertTrue(any("sha256sum" in line for line in self.ran()), self.ran())
        self.assertIn("building the image", result.stdout)
        self.assertIn("build failed", result.stderr)

    def test_a_script_that_stops_early_stops_the_build(self):
        pid_file = self.tmp / "build.pid"

        result = self.deploy(BUILD_HANGS=str(pid_file), SQLITE_EXIT="1")

        self.assertNotEqual(result.returncode, 0)
        with self.assertRaises(ProcessLookupError):
            os.kill(int(pid_file.read_text()), 0)

    def test_extra_arguments_go_to_the_build_and_the_release(self):
        result = self.deploy("--no-cache")

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue(self.builds()[0].endswith("--no-cache"), self.builds())
        self.assertTrue(self.releases()[0].endswith("--no-cache"), self.releases())

    def test_the_library_from_git_config_is_the_default(self):
        self.configure_library(self.tmp / "metadata.db")

        result = self.deploy(CALIBRE_DB="")

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue(self.releases(), self.ran())

    def test_calibre_db_overrides_git_config(self):
        self.configure_library(self.tmp / "elsewhere.db")

        result = self.deploy()

        self.assertEqual(result.returncode, 0, result.stderr)

    def test_no_library_at_all_says_how_to_set_one(self):
        result = self.deploy(CALIBRE_DB="")

        self.assertNotEqual(result.returncode, 0)
        self.assertIn("git config capsule.calibredb", result.stderr)
        self.assertFalse(self.log.exists(), "nothing should have run")

    def test_backs_up_before_deploying(self):
        result = self.deploy()

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("backup", self.ran())
        self.assertLess(self.ran().index("backup"), self.ran().index(self.releases()[0]))

    def test_a_failed_backup_warns_but_still_deploys(self):
        result = self.deploy(BACKUP_EXIT="1")

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue(self.releases(), self.ran())
        self.assertIn("backup failed", result.stderr)

    def test_deletes_from_calibre_after_the_backup_and_before_the_snapshot(self):
        result = self.deploy()

        self.assertEqual(result.returncode, 0, result.stderr)
        ran = self.ran()
        self.assertLess(ran.index("backup"), ran.index("delete"))
        self.assertLess(ran.index("delete"), ran.index("snapshot"))

    def test_data_only_syncs_without_deploying_the_app(self):
        result = self.deploy("--data-only")

        self.assertEqual(result.returncode, 0, result.stderr)
        ran = self.ran()
        self.assertNotIn("fly deploy", " ".join(ran))
        self.assertLess(ran.index("backup"), ran.index("delete"))
        self.assertLess(ran.index("delete"), ran.index("snapshot"))
        self.assertTrue(any("sha256sum /data/metadata.db" in line for line in ran), ran)

    def test_a_failed_calibre_delete_warns_but_still_deploys(self):
        result = self.deploy(DELETE_EXIT="1")

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue(self.releases(), self.ran())
        self.assertIn("still in Calibre", result.stderr)


class TestDeploySync(unittest.TestCase):
    """deploy.sh --data-only uploading to the stand-in server."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.server = self.tmp / "server"
        (self.server / "data").mkdir(parents=True)
        shutil.copy(ROOT / "deploy.sh", self.tmp / "deploy.sh")
        self.library = self.tmp / "metadata.db"
        with contextlib.closing(sqlite3.connect(self.library)) as conn, conn:
            conn.execute("CREATE TABLE books (title TEXT)")
            conn.execute("INSERT INTO books VALUES ('a book')")
        self.context = self.tmp / "context.db"
        self.context.write_bytes(b"book text")
        self.related = self.tmp / "related.db"  # Only there once a test writes it.
        self.log = self.tmp / "fly.log"
        for name, body in (("fly", FAKE_FLY.replace("{python}", sys.executable)),
                           ("python3", '#!/bin/sh\ncase "$*" in "-c "*) cat > /dev/null ;; esac\nexit 0\n')):
            path = self.tmp / "bin" / name
            path.parent.mkdir(exist_ok=True)
            path.write_text(body)
            path.chmod(0o755)

    def deploy(self):
        self.log.write_text("")
        result = subprocess.run(
            ["bash", str(self.tmp / "deploy.sh"), "--data-only"], capture_output=True, text=True,
            env={
                **os.environ,
                "PATH": f"{self.tmp / 'bin'}{os.pathsep}{os.environ['PATH']}",
                "CALIBRE_DB": str(self.library),
                "CONTEXT_DB": str(self.context),
                "RELATED_DB": str(self.related),
                "FAKE_SERVER": str(self.server),
                "FLY_LOG": str(self.log),
            },
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        return result.stdout

    def calls(self, part):
        return [line for line in self.log.read_text().splitlines() if part in line]

    def test_uploads_both_files_the_library_compressed(self):
        self.deploy()

        data = self.server / "data"
        with contextlib.closing(sqlite3.connect(data / "metadata.db")) as conn:
            self.assertEqual(conn.execute("SELECT title FROM books").fetchall(), [("a book",)])
        self.assertEqual((data / "context.db").read_bytes(), b"book text")
        self.assertEqual(sorted(p.name for p in data.iterdir()), ["context.db", "metadata.db"])
        [library] = self.calls("> /data/metadata.db.new")
        self.assertIn("gunzip", library)
        [context] = self.calls("> /data/context.db.new")
        self.assertNotIn("gunzip", context)

    def test_uploads_the_related_highlights_when_there_are_any(self):
        self.related.write_bytes(b"neighbours")

        self.deploy()
        out = self.deploy()

        self.assertEqual((self.server / "data" / "related.db").read_bytes(), b"neighbours")
        self.assertIn("related.db on the volume is unchanged", out)

    def test_one_call_finds_that_nothing_changed(self):
        self.deploy()

        out = self.deploy()

        self.assertIn("metadata.db on the volume is unchanged", out)
        self.assertIn("context.db on the volume is unchanged", out)
        self.assertEqual(len(self.calls("ssh")), 1, self.log.read_text())

    def test_only_the_changed_file_is_uploaded(self):
        self.deploy()
        self.context.write_bytes(b"more book text")

        self.deploy()

        self.assertEqual((self.server / "data" / "context.db").read_bytes(), b"more book text")
        self.assertEqual(self.calls("> /data/metadata.db.new"), [])


if __name__ == "__main__":
    unittest.main()
