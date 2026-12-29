"""A comment made after the tick updates a branch must not leave the watch and the merge waiting on each other."""

import isolation  # noqa: F401
import unittest

import test_tick_merge_at_run_end


class AfterAnUpdate(test_tick_merge_at_run_end.Watched):
    """The delivery has a checkout, which stays at the head it pushed while GitHub brings the branch up to date."""

    def test_the_watch_answers_it_or_the_pr_merges(self):
        work = self.root / "checkout"
        work.mkdir()
        self.change(worktree=str(work))
        self.tools.head = lambda work, ref="HEAD": "a1"
        self.a_draft_each()
        self.behind = 1
        self.tick()
        self.assertEqual(self.tools.updated[0][1], "a1")
        self.update_lands()
        self.say()
        for _ in range(5):
            self.watch()
            self.finish()
            self.tick()
        self.assertTrue(self.merged or hasattr(self, "answering"), self.status())


for name in [name for name in dir(test_tick_merge_at_run_end.Watched) if name.startswith("test_")]:
    setattr(AfterAnUpdate, name, vars(AfterAnUpdate).get(name))  # its tests run in its own file
del name


if __name__ == "__main__":
    unittest.main()
