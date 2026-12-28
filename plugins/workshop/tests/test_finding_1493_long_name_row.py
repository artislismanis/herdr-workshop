"""A row with a long name is never wider than the list."""

import isolation  # noqa: F401
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from test_board_regression import Standing, make  # noqa: E402
from workshop.board import NOW  # noqa: E402
from workshop.boardview import columns  # noqa: E402


class LongName(Standing):
    def test_a_row_fits_the_list(self):
        run = make("1", "wait", reason="Ask: Which tax rate?")
        run.repo = "a-very-long-repository-name-here"
        self.put(run)
        self.board.tab, self.board.shown = NOW, True
        widths = [columns(line.text) for line in self.board.lines(57) if line.ref]
        self.assertTrue(widths)
        self.assertLessEqual(max(widths), 57)


if __name__ == "__main__":
    unittest.main()
