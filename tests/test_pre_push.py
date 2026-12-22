"""hooks/pre-push, driven by real `git push` runs into a local bare repository.

deploy.sh, npm and the venv's python are stand-ins that only log that they ran.
"""
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

HOOK = Path(__file__).resolve().parent.parent / "hooks" / "pre-push"


class TestPrePushHook(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.repo = self.tmp / "repo"
        self.remote = self.tmp / "remote.git"
        self.log = self.tmp / "log"

        # No GIT_* from outside: these tests also run inside the hook itself.
        self.env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_") and k != "CALIBRE_DB"}
        self.env.update(
            HOME=str(self.tmp), GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1",
            GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@example.invalid",
            GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@example.invalid",
            PATH=f"{self.tmp / 'bin'}{os.pathsep}{os.environ['PATH']}",
        )

        self.git("init", "-q", "--bare", "-b", "main", str(self.remote), cwd=self.tmp)
        self.git("init", "-q", "-b", "main", str(self.repo), cwd=self.tmp)
        self.git("remote", "add", "origin", str(self.remote))
        self.git("config", "core.hooksPath", "hooks")
        self.git("config", "capsule.calibredb", "/library/metadata.db")

        (self.repo / "hooks").mkdir()
        if HOOK.exists():
            shutil.copy(HOOK, self.repo / "hooks" / "pre-push")
        self.stub(self.tmp / "bin" / "npm", "echo css >> {log}")
        self.stub(self.repo / "venv" / "bin" / "python", 'echo tests >> {log}; exit "${{TESTS_EXIT:-0}}"')
        self.stub(self.repo / "deploy.sh", 'echo "deploy $CALIBRE_DB${{1:+ $*}}" >> {log}; exit "${{DEPLOY_EXIT:-0}}"')
        (self.repo / ".gitignore").write_text("venv/\n")
        self.commit("first")

    def stub(self, path, body):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("#!/bin/sh\n" + body.format(log=self.log) + "\n")
        path.chmod(0o755)

    def git(self, *args, cwd=None, **env):
        return subprocess.run(
            ["git", *args], cwd=cwd or self.repo, env={**self.env, **env},
            capture_output=True, text=True, check=True,
        ).stdout.strip()

    def commit(self, name):
        (self.repo / name).write_text(name)
        self.git("add", "-A")
        self.git("commit", "-q", "-m", name)

    def push(self, *refs, cwd=None, **env):
        return subprocess.run(
            ["git", "push", "-q", "origin", *(refs or ["main"])], cwd=cwd or self.repo,
            env={**self.env, **env}, capture_output=True, text=True,
        )

    def ran(self):
        return self.log.read_text().splitlines() if self.log.exists() else []

    def remote_main(self):
        return self.git("for-each-ref", "--format=%(objectname)", "refs/heads/main", cwd=self.remote)

    def assert_cancelled(self, result, message):
        self.assertNotEqual(result.returncode, 0, result.stderr)
        self.assertIn(message, result.stderr)

    def test_pushing_main_builds_tests_and_deploys(self):
        result = self.push()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.ran(), ["css", "tests", "deploy /library/metadata.db"])
        self.assertEqual(self.remote_main(), self.git("rev-parse", "HEAD"))

    def test_calibre_db_variable_wins_over_the_config(self):
        self.push(CALIBRE_DB="/other/metadata.db")
        self.assertIn("deploy /other/metadata.db", self.ran())

    def test_other_branches_push_without_deploying(self):
        self.git("checkout", "-q", "-b", "feature")
        result = self.push("feature")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.ran(), [])

    def push_twice(self, **env):
        """A first push, then one with nothing new to send. Returns the second."""
        self.assertEqual(self.push().returncode, 0)
        self.log.unlink()
        return self.push(**env)

    def test_push_with_nothing_new_syncs_the_data_only(self):
        result = self.push_twice()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.ran(), ["deploy /library/metadata.db --data-only"])

    def test_uncommitted_changes_do_not_stop_a_data_sync(self):
        self.assertEqual(self.push().returncode, 0)
        self.log.unlink()
        (self.repo / "first").write_text("edited")
        result = self.push()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.ran(), ["deploy /library/metadata.db --data-only"])

    def test_failed_data_sync_is_reported(self):
        result = self.push_twice(DEPLOY_EXIT="1")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("data sync failed", result.stderr)

    def test_nothing_new_on_another_branch_syncs_nothing(self):
        self.assertEqual(self.push().returncode, 0)
        self.git("checkout", "-q", "-b", "feature")
        self.log.unlink()
        self.assertEqual(self.push("main").returncode, 0)
        self.assertEqual(self.ran(), [])

    def test_nothing_new_while_main_is_ahead_syncs_nothing(self):
        self.git("push", "-q", "--no-verify", "origin", "main:other", "main")
        self.commit("second")
        self.assertEqual(self.push("main~1:other").returncode, 0)
        self.assertEqual(self.ran(), [])

    def test_failing_tests_cancel_the_push_and_skip_the_deploy(self):
        self.assert_cancelled(self.push(TESTS_EXIT="1"), "tests failed")
        self.assertEqual(self.ran(), ["css", "tests"])
        self.assertEqual(self.remote_main(), "")

    def test_failed_deploy_cancels_the_push_and_is_retried(self):
        self.assert_cancelled(self.push(DEPLOY_EXIT="1"), "deploy.sh failed")
        self.assertEqual(self.remote_main(), "")
        self.assertEqual(self.push().returncode, 0)
        self.assertEqual(self.ran().count("deploy /library/metadata.db"), 2)

    def test_push_lost_after_a_deploy_does_not_deploy_twice(self):
        # Stands in for GitHub dropping the connection while the deploy was running.
        refuse = self.remote / "hooks" / "pre-receive"
        self.stub(refuse, "exit 1")
        self.assertNotEqual(self.push().returncode, 0)
        refuse.unlink()
        result = self.push()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.ran().count("deploy /library/metadata.db"), 1)

    def test_uncommitted_changes_cancel_the_push(self):
        (self.repo / "first").write_text("edited")
        self.assert_cancelled(self.push(), "uncommitted changes")
        self.assertEqual(self.ran(), [])

    def test_untracked_files_cancel_the_push_except_under_claude(self):
        (self.repo / "new.py").write_text("")
        self.assert_cancelled(self.push(), "uncommitted changes")
        (self.repo / "new.py").unlink()
        (self.repo / ".claude").mkdir()
        (self.repo / ".claude" / "note").write_text("")
        result = self.push()
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_main_must_be_the_commit_checked_out(self):
        self.git("checkout", "-q", "-b", "feature")
        self.commit("second")
        self.assert_cancelled(self.push("main"), "check out main")
        self.assertEqual(self.ran(), [])

    def test_a_linked_worktree_cannot_deploy(self):
        linked = self.tmp / "linked"
        self.git("worktree", "add", "-q", "-b", "feature", str(linked))
        self.assert_cancelled(self.push("feature:main", cwd=linked), "main checkout")
        self.assertEqual(self.ran(), [])

    def test_remote_commits_we_lack_cancel_the_push_before_deploying(self):
        self.push()
        other = self.tmp / "other"
        self.git("clone", "-q", str(self.remote), str(other), cwd=self.tmp)
        self.git("commit", "-q", "--allow-empty", "-m", "elsewhere", cwd=other)
        self.git("push", "-q", "origin", "main", cwd=other)
        self.log.unlink(missing_ok=True)
        self.commit("second")
        self.assertNotEqual(self.push().returncode, 0)
        self.assertEqual(self.ran(), [])

    def test_no_library_configured_cancels_the_push(self):
        self.git("config", "--unset", "capsule.calibredb")
        self.assert_cancelled(self.push(), "git config capsule.calibredb")
        self.assertEqual(self.ran(), [])


if __name__ == "__main__":
    unittest.main()
