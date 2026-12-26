"""A layer of a stack workshop built is tried against a PR outside that stack."""

import isolation  # noqa: F401
import unittest

from test_merge_clash import World, url


class StackLayer(World):
    def test_an_upper_layer_that_clashes_with_an_outside_pr_is_listed(self):
        self.pr(1, base="main")
        self.pr(2, below="DE-101", base="workshop/DE-101")
        self.pr(3, base="main")
        self.bases[url(2)] = "workshop/DE-101"
        self.clash(2, 3)
        self.tick()
        self.assertEqual([one["prs"] for one in self.current()[0]], [[url(2), url(3)]])


if __name__ == "__main__":
    unittest.main()
