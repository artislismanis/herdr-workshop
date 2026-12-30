"""A merge of the PR above must not land a layer that has a merge order."""

import isolation  # noqa: F401
import unittest

from test_merge_wait import LOWER, URL, Waits, ours  # noqa: E402
from workshop.engine_base import Stop  # noqa: E402
from workshop.merging import merge  # noqa: E402
from workshop.shell import ToolError  # noqa: E402


class OrderBelow(Waits):
    def test_a_merge_above_does_not_land_an_ordered_layer(self):
        lower = ours("DE-8")
        lower.pr, lower.merge_after = LOWER, "the build is out"
        self.engine.store.save(lower)
        self.tools.stacked, self.tools.below = True, (LOWER,)
        self.tools.pr = {"isDraft": False, "baseRefName": "layer1", "reviewDecision": "APPROVED"}
        self.tools.against_base = lambda url, head: {"behind": 0, "base": "base1", "branch": "layer1", "mergeable": "MERGEABLE"}
        try:
            merge(self.engine, self.cfg, URL)
        except (Stop, ToolError):
            pass
        self.assertEqual(self.merged, [])


if __name__ == "__main__":
    unittest.main()
