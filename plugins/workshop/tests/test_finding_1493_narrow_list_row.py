"""A row is never wider than a narrow list."""

import isolation  # noqa: F401
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from test_board_regression import Standing, make  # noqa: E402
from workshop.board import NOW  # noqa: E402
from workshop.boardview import columns  # noqa: E402


class NarrowList(Standing):
    def test_a_row_fits_a_list_of_20_columns(self):
        self.put(make("1", "wait", reason="Ask: Which tax rate?"))
        self.board.tab, self.board.shown = NOW, True
        widths = [columns(line.text) for line in self.board.lines(20) if line.ref]
        self.assertTrue(widths)
        self.assertLessEqual(max(widths), 20)


if __name__ == "__main__":
    unittest.main()
