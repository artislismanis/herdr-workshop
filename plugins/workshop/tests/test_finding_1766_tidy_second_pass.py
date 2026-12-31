"""`workshop tidy` says which commit it saved, even where the checkout set aside at the merge then stays."""

import isolation  # noqa: F401
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import test_leftovers as base  # noqa: E402
from test_leftovers import PR, git  # noqa: E402
from workshop.shell import ToolError  # noqa: E402


class SecondPassRefused(base.World):
    def test_the_ref_saved_in_the_first_pass_is_still_printed(self):
        head = git(self.work, "rev-parse", "HEAD")
        lone = self.commit("reset away")
        git(self.work, "reset", "-q", "--hard", head)
        self.tools.pr = {"state": "MERGED", "headRefOid": head}
        old = self.work.with_name("old")
        git(self.repo, "worktree", "add", "-q", "-b", "workshop/7-old", str(old))
        aside = {"worktree": str(old), "branch": "workshop/7-old", "pane": "", "step_pane": ""}
        run = self.stopped(repo_path=str(self.repo), pr=PR, stands="finished", left_as="merged", merged_by="ann", set_aside=[aside])
        self.stopped(key="8", repo_path=str(self.repo), worktree=str(old), branch="workshop/7-old")
        with self.assertRaises(ToolError) as said:
            self.engine.tidy(run)
        self.assertFalse(self.work.exists())
        self.assertIn("shares its worktree with r/8", str(said.exception))
        self.assertIn(lone[:12], str(said.exception))


if __name__ == "__main__":
    unittest.main()
