"""Two steps with the same words each keep their line: features/question_guard.md."""

import isolation  # noqa: F401
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import test_gate_background  # noqa: E402


class SameStep(test_gate_background.Background):
    def test_a_step_said_twice_keeps_both_lines(self):
        build = "## Release steps\n\n### On preprod\n- Restart the service.\n\n### On prod\n- Restart the service.\n"
        found = self.steps(build, "- Restart the service.")
        self.assertEqual(sum(line.endswith(": Restart the service.") for line in found), 2, found)


if __name__ == "__main__":
    unittest.main()
