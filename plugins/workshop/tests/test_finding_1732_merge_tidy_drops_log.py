"""The tidy at a merge keeps a commit that only the log of the merged branch has."""

import isolation  # noqa: F401
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import test_leftovers as base  # noqa: E402
from test_leftovers import PR, git  # noqa: E402


class CommitResetAwayBeforeTheMerge(base.World):
    def setUp(self):
        super().setUp()
        self.source.is_closed = False

    def test_the_merge_keeps_a_commit_that_was_reset_away(self):
        head = git(self.work, "rev-parse", "HEAD")
        self.commit("reset away")
        lone = git(self.work, "rev-parse", "HEAD")
        git(self.work, "reset", "-q", "--hard", head)
        self.tools.pr = {"state": "MERGED", "isDraft": False, "reviewDecision": "APPROVED", "headRefOid": head, "baseRefName": "main", "mergeCommit": {"oid": head}, "body": ""}
        self.engine.land(self.stopped(repo_path=str(self.repo), pr=PR, stands="finished"))
        self.assertEqual(git(self.repo, "rev-list", lone, "--not", "--all", "--reflog"), "")


if __name__ == "__main__":
    unittest.main()
