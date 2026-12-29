"""A checkout kept for a program isn't the one the checks after a merge run in: docs/how-to/deploy.md."""

import isolation  # noqa: F401
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import test_engine_after_merge as landing  # noqa: E402


class HeldAtMerge(unittest.TestCase):
    URL = landing.Deploy.URL
    setUp, delivered, merged = landing.Deploy.setUp, landing.Deploy.delivered, landing.Deploy.merged

    def test_the_checks_dont_run_in_the_checkout_a_program_holds(self):
        self.merged("dev", "## After merge\n\n- x")
        with mock.patch.object(self.tools, "processes_in", return_value=["41 hunk"]):
            run = self.engine.land(self.delivered(branch="workshop/7"))
            self.engine._prepare(run)
        self.assertEqual(run.branch, "workshop/7-after-merge")

    def held_at_merge(self):
        """A merge with a program in the PR's checkout, then the new checkout for the checks. `self.held` lists what has a program."""
        def checkout(repo, branch, base):
            path = self.root / branch.replace("/", "-")
            path.mkdir(exist_ok=True)
            return path

        self.held = {self.tools.work}
        self.merged("dev", "## After merge\n\n- x")
        for name, stand_in in (("worktree", checkout), ("processes_in", lambda work, panes=(), reviews=(): ["41 hunk"] if work in self.held else [])):
            mock.patch.object(self.tools, name, stand_in).start()
        self.addCleanup(mock.patch.stopall)
        run = self.engine.land(self.delivered(branch="workshop/7"))
        self.engine._prepare(run)
        return run

    def test_tidy_takes_the_new_checkout_and_the_kept_one(self):
        run, self.held = self.held_at_merge(), set()
        new, run.stands = Path(run.worktree), "finished"
        self.engine.tidy(run)
        self.assertEqual((run.worktree, self.tools.removed), ("", [new, self.tools.work]))

    def test_the_kept_one_comes_back_once_the_new_one_has_gone(self):
        run = self.held_at_merge()
        self.engine._tidy(run)
        self.assertEqual((run.worktree, run.branch), (str(self.tools.work), "workshop/7"))

    def test_the_next_try_gets_another_checkout_where_a_program_holds_the_new_one_too(self):
        run = self.held_at_merge()
        self.held.add(Path(run.worktree))
        self.engine._tidy(run)
        self.engine._prepare(run)
        self.assertEqual((run.branch, [one["branch"] for one in run.set_aside]), ("workshop/7-2-after-merge", ["workshop/7", "workshop/7-after-merge"]))

    def test_a_drop_finds_the_kept_one_where_no_new_checkout_got_made(self):
        run, self.held = self.held_at_merge(), set()
        run.worktree, self.tools.on_branch = "", "workshop/7"
        self.engine._clear_dropped(run)
        self.assertEqual(self.tools.removed, [self.tools.work])


if __name__ == "__main__":
    unittest.main()
