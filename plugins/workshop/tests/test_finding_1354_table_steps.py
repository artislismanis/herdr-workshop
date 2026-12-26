"""Each row of a table of release steps has a line of its own: features/question_guard.md."""

import isolation  # noqa: F401
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import test_gate_background  # noqa: E402

TABLE = "| Step | Where |\n|---|---|\n| flush the cache | prod |\n| restart the worker | prod |\n"


class TableSteps(test_gate_background.Background):
    def test_two_rows_never_share_a_line(self):
        found = self.steps(f"## Release steps\n\n{TABLE}", TABLE)
        self.assertEqual([("flush" in line, "restart" in line) for line in found if "flush" in line or "restart" in line], [(True, False), (False, True)], found)


if __name__ == "__main__":
    unittest.main()
