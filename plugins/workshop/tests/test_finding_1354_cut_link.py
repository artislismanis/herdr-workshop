"""A cut line links to a place that holds the whole text: features/question_guard.md."""

import isolation  # noqa: F401
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import test_asks  # noqa: E402
import test_gate_background  # noqa: E402


class CutLink(test_gate_background.Background):
    def test_a_long_step_the_pr_never_had_does_not_link_to_the_pr(self):
        found = self.steps("## Release steps\n\n- Upload it.\n", "- Upload it.\n- " + "z" * 400, pr=test_asks.PR)
        [long] = [line for line in found if "zzz" in line]
        self.assertIn("The whole text: ", long)
        self.assertFalse(long.endswith(test_asks.PR), long)


if __name__ == "__main__":
    unittest.main()
