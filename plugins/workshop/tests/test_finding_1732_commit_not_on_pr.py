"""The hourly look keeps a merged worktree that the merge kept for a commit the PR lacks."""

import isolation  # noqa: F401
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import test_leftovers as base  # noqa: E402
from test_leftovers import PR, git  # noqa: E402


class CommitNotOnThePR(base.World):
    def setUp(self):
        super().setUp()
        self.source.is_closed = False

    def test_a_commit_made_after_the_last_push_keeps_the_worktree(self):
        head = git(self.work, "rev-parse", "HEAD")
        self.commit("never pushed")
        self.tools.pr = {"state": "MERGED", "isDraft": False, "reviewDecision": "APPROVED", "headRefOid": head, "baseRefName": "main", "mergeCommit": {"oid": head}, "body": ""}
        self.engine.land(self.stopped(repo_path=str(self.repo), pr=PR, stands="finished"))
        kept = [e["reason"] for e in self.engine.store.history() if e["type"] == "kept_worktree"]
        self.assertEqual(kept, ["it has commits that aren't on the PR"])
        self.look()
        self.assertTrue(self.work.exists())


if __name__ == "__main__":
    unittest.main()
