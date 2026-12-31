"""A commit stays where a log in `reftable` holds it only as the commit a line moved from."""

import isolation  # noqa: F401
import os
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import test_leftovers as base  # noqa: E402
from test_leftovers import PR, git  # noqa: E402


class LogsInReftable(base.World):
    def setUp(self):
        made = mock.patch.dict(os.environ, {"GIT_DEFAULT_REF_FORMAT": "reftable"})
        made.start()
        self.addCleanup(made.stop)
        super().setUp()
        self.source.is_closed = False

    def lost(self, commit):
        return git(self.repo, "rev-list", commit, "--not", "--all", "--reflog")

    def test_the_merge_keeps_a_commit_whose_own_line_ran_out(self):
        self.assertEqual(git(self.work, "rev-parse", "--show-ref-format"), "reftable")
        head = git(self.work, "rev-parse", "HEAD")
        lone = self.commit("reset away")
        git(self.work, "reset", "-q", "--hard", head)
        for log in ("HEAD", "refs/heads/workshop/7"):  # as git does once that line is too old and the next one isn't
            git(self.work, "reflog", "delete", f"{log}@{{1}}")
            self.assertNotIn(lone, git(self.work, "log", "--walk-reflogs", "--format=%H", log, "--"))
        self.assertEqual(self.lost(lone), "")  # git still holds it before the merge
        self.tools.pr = {"state": "MERGED", "isDraft": False, "reviewDecision": "APPROVED", "headRefOid": head, "baseRefName": "main", "mergeCommit": {"oid": head}, "body": ""}
        self.engine.land(self.stopped(repo_path=str(self.repo), pr=PR, stands="finished"))
        self.assertEqual(self.lost(lone), "")


if __name__ == "__main__":
    unittest.main()
