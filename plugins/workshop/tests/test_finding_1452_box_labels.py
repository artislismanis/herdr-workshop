"""A box can't add an option or a mark that workshop didn't give: features/question_guard.md."""

import isolation  # noqa: F401
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from test_principal_box import TWO, Box, Gates  # noqa: E402


class BoxLabels(Box):
    gate = Gates.gate

    def test_a_second_option_that_differs_by_its_mark_alone_is_refused(self):
        lines, options = self.work_item()
        self.assertEqual(self.ask((lines, options)), "")
        self.assertIn("Refused: ", self.ask((lines, [("Queue r/7 (Recommended)", "It only checks, nothing runs."), *options])))

    def test_a_mark_on_an_option_that_is_not_the_pick_is_refused(self):
        self.gate(f"plan asks: {TWO}")
        lines, options = self.told("r/1", "Go")
        self.assertEqual(self.ask((lines, options)), "")
        marked = [(f"{label} (Recommended)" if label == "Use the old one" else label, gain) for label, gain in options]
        self.assertIn("Refused: ", self.ask((lines, marked)))


del Box, Gates  # or their own tests would run here too


if __name__ == "__main__":
    unittest.main()
