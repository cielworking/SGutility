import importlib.util
import subprocess
import tempfile
import unittest
from contextlib import chdir
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("publish", ROOT / "scripts/publish-generated.py")
publisher = importlib.util.module_from_spec(spec)
spec.loader.exec_module(publisher)


class WorkflowTests(unittest.TestCase):
    def test_writers_queue_before_checkout_and_share_publisher(self):
        for name in ("checkpoint-traffic.yml", "weather.yml", "SGutility-update-data.yml"):
            with self.subTest(name=name):
                workflow = (ROOT / ".github/workflows" / name).read_text(encoding="utf-8")
                self.assertIn("concurrency:\n  group: dashboard-data\n  queue: max", workflow)
                self.assertIn("ref: main", workflow)
                self.assertIn("skip_push: true", workflow)
                self.assertIn("run: python scripts/publish-generated.py", workflow)
                self.assertNotIn("checkout --theirs", workflow)


class PublishingTests(unittest.TestCase):
    def setUp(self):
        tmp = self.enterContext(tempfile.TemporaryDirectory())
        self.remote = Path(tmp) / "remote"
        self.job = Path(tmp) / "job"
        self.run_git(tmp, "init", "-q", "-b", "main", str(self.remote))
        (self.remote / "data").mkdir()
        (self.remote / "local.html").write_text("initial")
        self.commit(self.remote, "data/feed.json", "initial")
        # Use real commits and rebases, with both sides in one local repository.
        # Stub only the transport so the tests never contact an external remote.
        self.run_git(self.remote, "worktree", "add", "-qb", "job", str(self.job))
        self.commit(self.job, "data/feed.json", "generated")
        self.enterContext(patch.object(publisher, "fetch_main", lambda: publisher.revision("main")))
        self.push = self.enterContext(patch.object(publisher, "push_main"))

    @staticmethod
    def run_git(folder, *args):
        return subprocess.run(["git", "-c", "user.name=Test", "-c", "user.email=test@example.org",
                               "-c", "commit.gpgSign=false", *args],
                              cwd=folder, capture_output=True, text=True, check=True)

    def commit(self, folder, name, content):
        (folder / name).write_text(content)
        self.run_git(folder, "add", ".")
        self.run_git(folder, "commit", "-qm", content)

    def test_moved_ref_is_retried_without_losing_newer_page_or_staging_leftovers(self):
        def race():
            if self.push.call_count == 1:
                self.commit(self.remote, "travel.html", "newer upstream page")
                return subprocess.CompletedProcess("push", 1, "remote rejected (cannot lock ref 'refs/heads/main')")
            return self.run_git(self.remote, "merge", "--ff-only", "job")

        self.push.side_effect = race
        (self.job / "local.html").write_text("unpublished")
        with chdir(self.job), patch.object(publisher.time, "sleep"):
            publisher.publish()
        self.assertEqual(self.push.call_count, 2)
        self.assertEqual((self.remote / "data/feed.json").read_text(), "generated")
        self.assertEqual((self.remote / "travel.html").read_text(), "newer upstream page")
        self.assertEqual((self.remote / "local.html").read_text(), "initial")
        self.assertEqual((self.job / "local.html").read_text(), "unpublished")

    def test_conflicting_feed_is_never_overwritten(self):
        self.commit(self.remote, "data/feed.json", "newer")
        with chdir(self.job), self.assertRaisesRegex(RuntimeError, "Newer upstream data"):
            publisher.publish()
        self.assertEqual((self.remote / "data/feed.json").read_text(), "newer")
        self.push.assert_not_called()

    def test_do_not_retry_permission_denial_on_unchanged_branch(self):
        self.push.return_value = subprocess.CompletedProcess("push", 1, "Permission denied")
        with chdir(self.job), patch.object(publisher.time, "sleep") as wait:
            with self.assertRaises(subprocess.CalledProcessError):
                publisher.publish()
            wait.assert_not_called()
        self.push.assert_called_once()
