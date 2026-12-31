"""A local branch behind the commit the second check read holds no new commit: features/second_check.md, "Fixed before the send-back"."""

import isolation  # noqa: F401
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import test_second_check as second  # noqa: E402
from workshop import tools  # noqa: E402


class BranchBehind(second.Checks):
    def git(self, repo, *args):
        return subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.test", "-c", "commit.gpgsign=false", *args], cwd=repo, capture_output=True, text=True, check=True).stdout.strip()

    def test_a_branch_behind_the_checked_commit_is_still_sent_back(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        repo = Path(folder.name)
        self.git(repo, "init", "-q")
        self.git(repo, "commit", "-q", "--allow-empty", "-m", "built")
        built = self.git(repo, "rev-parse", "HEAD")
        updated = self.git(repo, "commit-tree", "HEAD^{tree}", "-p", built, "-m", "Update branch, on GitHub")
        self.tools.heads = [updated]  # the PR's head, which the local branch doesn't have
        self.checked(second.NOT_SAFE, stands="finished")
        run = self.run_()
        self.tools.statuses[run.agent] = "idle"
        self.engine.send_to(run, "build", "fix the total")
        run = self.run_()
        run.step, run.phase = run.index_of("qa"), "prompted"
        run.set_command(4242, "began")
        self.engine.save(run)
        self.tools.head = lambda work, ref="HEAD": tools.Tools.head(None, repo)
        self.tools.own_commits = lambda work, since, tip="HEAD": tools.Tools.own_commits(None, repo, since)
        self.tools.unread_commits = lambda work, read, tip: tools.Tools.unread_commits(None, repo, read, "HEAD")
        self.tools.contains = lambda work, commit: tools.Tools.contains(None, repo, commit)
        self.tick()
        self.assertEqual(self.kinds("sent_to")[-1]["sender"], "second-check")


if __name__ == "__main__":
    unittest.main()
