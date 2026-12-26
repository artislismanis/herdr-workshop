"""A step beside a passed live check is still a step: features/question_guard.md."""

import isolation  # noqa: F401
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import test_gate_background  # noqa: E402


class LiveCheckTail(test_gate_background.Background):
    def test_a_step_right_after_or_under_the_live_check_is_listed(self):
        for tail in ("Then purge the cache by hand.", "  - Purge the cache by hand."):
            with self.subTest(tail):
                found = self.steps(f"## Release steps\n\n{test_gate_background.LIVE}\n{tail}\n", tail, live_check_md="VERDICT: PASS\n")
                self.assertIn("urge the cache by hand.", " ".join(found))


if __name__ == "__main__":
    unittest.main()
