"""A clash shows once both PRs land on one branch, though no head moved."""

import isolation  # noqa: F401
import unittest

from test_merge_clash import World, url


class Retarget(World):
    def test_a_pr_moved_onto_the_same_branch_is_listed(self):
        self.pr(1)
        self.pr(2)
        self.bases[url(2)] = "release"
        self.clash(1, 2)
        self.tick()
        self.assertEqual(self.current()[0], [])
        self.bases[url(2)] = "main"
        self.tick()
        self.assertEqual([one["prs"] for one in self.current()[0]], [[url(1), url(2)]])


if __name__ == "__main__":
    unittest.main()
