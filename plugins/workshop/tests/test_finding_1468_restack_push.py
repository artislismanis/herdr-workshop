"""A stacked layer can move as `open-pr` runs, and that move pushes the branch."""

import isolation  # noqa: F401
import unittest

from test_early_pr import BLOCKS, Early
from workshop.engine_base import CI_SETTLE
from workshop.store import Run

HIT = "`stripe-access-token`: `a.py:3`"


class RestackPush(Early):
    def test_a_moved_layer_is_not_pushed_ahead_of_a_secret_hit(self):
        self.to_review()
        self.says("ai-review", BLOCKS)
        self.engine.store.save(Run(repo="repo", key="DE-0", repo_path=str(self.root), base="main", pipeline={"steps": []}, branch="workshop/DE-0"))
        self.run_.below, self.run_.below_head = "DE-0", "below1"
        self.engine.save(self.run_)
        self.tools.tips = {**self.tools.tips, "workshop/DE-0": "below2"}
        self.tools.ancestor = False
        self.tools.leaked = ([HIT], "")
        self.says("build")
        self.assertIn(HIT, self.run_.reason)
        self.assertEqual(getattr(self.tools, "forced", []), [], self.run_.reason)


if __name__ == "__main__":
    unittest.main()
