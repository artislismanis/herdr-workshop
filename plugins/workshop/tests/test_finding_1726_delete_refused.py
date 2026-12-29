"""A trial still logs its result where GitHub refuses to delete its branch: features/merge_together.md."""

import isolation  # noqa: F401
import unittest

import test_merge_together
from test_merge_clash import git


class DeleteRefused(test_merge_together.World):
    def test_a_branch_that_github_keeps_does_not_hold_back_the_result(self):
        link = self.begin()
        git(self.git.origin, "config", "receive.denyDeletes", "true")
        self.prs[link]["checks"] = test_merge_together.GREEN
        for _ in range(3):
            self.tick()
        self.assertEqual(self.prs[link]["state"], "CLOSED")
        self.assertEqual([event["result"] for event in self.kinds("merge_trial")], ["passed"])


def load_tests(loader, tests, pattern):  # only the new test, not every test of the class it reuses
    return unittest.TestSuite([DeleteRefused("test_a_branch_that_github_keeps_does_not_hold_back_the_result")])


if __name__ == "__main__":
    unittest.main()
