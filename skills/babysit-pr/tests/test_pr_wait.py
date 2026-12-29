import importlib.machinery
import importlib.util
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

path = Path(__file__).resolve().parents[1] / "scripts" / "pr-wait"
loader = importlib.machinery.SourceFileLoader("pr_wait", str(path))
spec = importlib.util.spec_from_loader(loader.name, loader)
mod = importlib.util.module_from_spec(spec)
loader.exec_module(mod)


def pr(head):
    return dict(state="OPEN", url="https://example.invalid/pr", headRefOid=head,
                baseRefName="main", baseRef={"target": {"oid": "base"}},
                mergeStateStatus="CLEAN", viewer="viewer", author={"login": "author"},
                comments={"nodes": []}, reviews={"nodes": []}, reviewThreads={"nodes": []})


class TestReadiness(unittest.TestCase):
    def test_identical_check_names_on_new_head_need_two_new_head_polls(self):
        with tempfile.TemporaryDirectory() as directory, patch.object(mod, "STATE_DIR", Path(directory)):
            watcher = mod.Watcher("owner/repo", 1, "green", 5)
            watcher.required = {"build"}
            watcher.fetch_checks = lambda: {"build": {"name": "build", "bucket": "pass", "link": "link"}}
            head = "aaaaaaa"
            watcher.fetch_pr = lambda: pr(head)
            watcher.behind = lambda *args: ""
            watcher.poll()
            head = "bbbbbbb"
            watcher.poll()  # must not exit green based on the previous head
            with self.assertRaises(SystemExit) as result:
                watcher.poll()
            self.assertEqual(result.exception.code, 0)

    def test_a_push_between_the_pr_and_its_checks_is_never_called_green(self):
        """The checks of a poll may belong to a newer head. The next poll shows it, so that head starts over."""
        with tempfile.TemporaryDirectory() as directory, patch.object(mod, "STATE_DIR", Path(directory)):
            watcher = mod.Watcher("owner/repo", 1, "green", 5)
            watcher.required = {"build"}
            watcher.behind = lambda *args: ""
            heads = iter(["aaaaaaa", "bbbbbbb", "bbbbbbb"])
            watcher.fetch_pr = lambda: pr(next(heads))
            # Read while the pull request already points at bbbbbbb.
            watcher.fetch_checks = lambda: {"build": {"name": "build", "bucket": "pass", "link": "link"}}
            watcher.poll()
            watcher.poll()
            with self.assertRaises(SystemExit) as result:
                watcher.poll()
            self.assertEqual(result.exception.code, 0)


class TestRequiredBot(unittest.TestCase):
    def test_a_required_bot_that_was_still_pending_is_part_of_the_comparison(self):
        """Poll 1 reads the first commit with CodeRabbit pending. A push lands between the two reads of poll 2."""
        with tempfile.TemporaryDirectory() as directory, patch.object(mod, "STATE_DIR", Path(directory)):
            watcher = mod.Watcher("owner/repo", 1, "green", 5)
            watcher.required = {"build", "CodeRabbit"}
            watcher.behind = lambda *args: ""
            watcher.fetch_pr = lambda: pr("aaaaaaa")
            buckets = iter(["pending", "pass"])
            watcher.fetch_checks = lambda: {name: {"name": name, "bucket": bucket, "link": "link", "description": ""}
                                            for name, bucket in (("build", "pass"), ("CodeRabbit", next(buckets)))}
            watcher.poll()
            watcher.poll()  # these may be the next commit's checks


if __name__ == "__main__":
    unittest.main()
