"""A restart that stops partway leaves the saved run with its worktree and branch, also where a review left an old security fault unread."""

import isolation  # noqa: F401
import unittest
from unittest import mock

import test_pre_existing_tests as base
from test_pre_existing import finding
from workshop import hidden


class CutOff(base.Old):
    VISIBILITY = "PUBLIC"

    def test_the_saved_run_still_has_its_worktree(self):
        self.start("ai-review")
        (self.folder / "ai-review.md").write_text(f"## Findings\n\n{finding(summary='Security: a hole')}VERDICT: PASS\n", encoding="utf-8")
        self.engine._stop_run(self.run_, "you stopped it", "rule")
        self.engine.save(self.run_)
        before = self.engine.store.load("repo", "old-bug")
        self.assertTrue(before.worktree and before.branch)
        with mock.patch.object(self.engine, "_clear_branch"), mock.patch.object(hidden, "set_aside", side_effect=OSError("disk full")), self.assertRaises(OSError):
            self.engine.start("repo", "old-bug", self.repo, "main", self.run_.pipeline, self.engine.source_for(self.run_), commands=self.COMMANDS, restart=True)
        after = self.engine.store.load("repo", "old-bug")
        self.assertEqual((after.worktree, after.branch), (before.worktree, before.branch))


if __name__ == "__main__":
    unittest.main()
