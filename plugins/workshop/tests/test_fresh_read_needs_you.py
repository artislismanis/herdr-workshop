"""Findings sent to `build` from a review's NEEDS_YOU stop count as a send-back: features/fresh_read.md."""

import isolation  # noqa: F401
import unittest

from test_fresh_read import Reading

ASKS = "## Decision\n\nAsk: Fix it?\nWhy now: It breaks.\nOption 1: Fix it. Costs a round.\nOption 2: Leave it. Costs a fault.\nFixes: 1\nRecommendation: 1, checked.\n\n## Findings\n\n### F1 needs you: it breaks\n\nIn `a.py:1`.\n\nVERDICT: NEEDS_YOU\n"


class NeedsYou(Reading):
    def test_the_fix_sent_to_build_counts(self):
        run = self.review(self.begin(), ASKS)
        run = self.engine.send_to(run, "build", "Agreed, go with your recommendation")
        self.assertEqual((run.current["id"], run.fresh_read.get("count", 0)), ("build", 1))


if __name__ == "__main__":
    unittest.main()
