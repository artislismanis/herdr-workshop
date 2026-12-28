"""A stop for a secret in a stacked branch holds at the next tick too."""

import isolation  # noqa: F401
import unittest

from test_early_pr import BLOCKS, Early
from workshop.store import Run

HIT = "`stripe-access-token`: `a.py:3`"


class RetickPush(Early):
    def test_the_next_tick_does_not_push_what_the_stop_held_back(self):
        self.to_review()
        self.says("ai-review", BLOCKS)
        self.engine.store.save(Run(repo="repo", key="DE-0", repo_path=str(self.root), base="main", pipeline={"steps": []}, branch="workshop/DE-0"))
        self.run_.below, self.run_.below_head = "DE-0", "below1"
        self.engine.save(self.run_)
        self.tools.tips = {**self.tools.tips, "workshop/DE-0": "below2"}
        self.tools.ancestor = False
        self.tools.leaked = ([HIT], "")
        self.says("build")
        self.assertEqual((self.run_.stands, getattr(self.tools, "forced", [])), ("stop", []), self.run_.reason)
        self.tools.ancestor = True  # the move is made, only the push is left
        self.engine.restack(self.engine.store.load("repo", "DE-1"))  # what each tick does
        self.assertEqual(getattr(self.tools, "forced", []), [])


if __name__ == "__main__":
    unittest.main()
