"""The box and the list give one risk line for a sweep that has a saved risk: features/question_first.md."""

import isolation  # noqa: F401
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from test_typed_go import Typed  # noqa: E402

SWEEP = "sweep-docs-20261227"


def risk_lines(text):
    return [line.strip() for line in text.splitlines() if line.strip().startswith("Risk:")]


class SavedRisk(Typed):
    def test_the_box_of_a_sweep_with_a_saved_risk_says_what_the_list_says(self):
        self.source.backlog = lambda **_: []
        self.stop(SWEEP, stands="wait", step=1, reason="File these?", sweeping="docs", risk="high")
        box = self.told(f"r/{SWEEP}", "Go")[0]
        listed = risk_lines(self.run_main("needs-you")[1])
        self.assertTrue(listed)
        self.assertEqual(risk_lines(box), listed)


del Typed  # or its own tests would run here too


if __name__ == "__main__":
    unittest.main()
