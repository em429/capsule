"""docker-entrypoint.sh, run with stand-ins for the commands that need root."""

import os
import subprocess
import tempfile
import unittest
from pathlib import Path

ENTRYPOINT = Path(__file__).resolve().parent.parent / "docker-entrypoint.sh"


class TestEntrypoint(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.data = self.tmp / "data"
        self.data.mkdir()
        self.calls = self.tmp / "calls"
        self.stand_in("chown", 'echo "chown $*" >>"$CALLS"')
        self.stand_in("setpriv", 'echo "setpriv $*" >>"$CALLS"\nwhile [ "${1#--}" != "$1" ]; do shift; done\nexec "$@"')

    def stand_in(self, name, body):
        path = self.tmp / name
        path.write_text(f"#!/bin/sh\n{body}\n")
        path.chmod(0o755)

    def run_as(self, uid, *command):
        self.stand_in("id", f"echo {uid}")
        env = {"PATH": f"{self.tmp}:{os.environ['PATH']}", "CALLS": str(self.calls),
               "DATA_DIR": str(self.data), "HOME": "/root"}
        return subprocess.run(["sh", str(ENTRYPOINT), *command], env=env,
                              capture_output=True, text=True)

    def logged(self):
        return self.calls.read_text().splitlines() if self.calls.exists() else []

    def test_as_root_hands_over_the_volume_and_drops_privileges(self):
        result = self.run_as(0, "sh", "-c", 'echo "ran with $HOME"')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, "ran with /home/capsule\n")
        chown, setpriv = self.logged()
        self.assertEqual(chown, f"chown -R capsule:capsule {self.data}")
        self.assertTrue(setpriv.startswith(
            "setpriv --reuid=capsule --regid=capsule --init-groups "), setpriv)

    def test_without_root_only_runs_the_command(self):
        result = self.run_as(1000, "echo", "ran")
        self.assertEqual(result.stdout, "ran\n", result.stderr)
        self.assertEqual(self.logged(), [])

    def test_a_volume_that_cannot_be_handed_over_stops_the_start(self):
        self.stand_in("chown", "exit 1")
        result = self.run_as(0, "echo", "ran")
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(result.stdout, "")


if __name__ == "__main__":
    unittest.main()
