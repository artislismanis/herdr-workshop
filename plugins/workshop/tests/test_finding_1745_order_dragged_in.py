"""An order to merge in holds for a PR whose saved commit isn't its head: features/merge_together.md."""

import isolation  # noqa: F401
import unittest

import test_trial_merge
from test_merge_by_tick import GREEN
from test_merge_clash import git, url


class OrderDraggedIn(test_trial_merge.World):
    def test_an_ordered_pr_never_merges_with_a_pr_that_has_its_commits(self):
        for why, pushed, left_as in (("a review run, which pushes nothing", "", ""), ("someone rebased it since", "f" * 40, ""), ("its run was dropped and its PR is open", "head", "dropped")):
            with self.subTest(why):
                self.doCleanups()
                self.setUp()
                self.add(1), self.add(2)
                lower = self.git.head(8, {"8.md": "x\n"})
                self.prs[url(8)] = {"state": "OPEN", "head": lower, "checks": GREEN, "base": "main", "branch": "b8", "threads": 0}
                head = self.commit(f"{lower}^{{tree}}", lower)
                git(self.git.author, "push", "-qf", "origin", f"{head}:refs/pull/1/head")
                self.prs[url(1)]["head"] = head
                run = self.engine.store.load("repo", "DE-101")
                run.pushed = head
                self.engine.save(run)
                self.other("DE-108", pr=url(8), pushed=lower if pushed == "head" else pushed, merge_after="DE-7", left_as=left_as)
                self.tick()
                for link, *_ in self.opened:
                    self.green(link)
                self.assertEqual(self.prs[url(8)]["state"], "OPEN")


def load_tests(loader, tests, pattern):  # only the new test, not every test of the class it reuses
    return unittest.TestSuite([OrderDraggedIn("test_an_ordered_pr_never_merges_with_a_pr_that_has_its_commits")])


if __name__ == "__main__":
    unittest.main()
