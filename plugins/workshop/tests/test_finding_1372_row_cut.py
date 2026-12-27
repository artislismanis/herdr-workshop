"""The row of a run that waits for data says how far it is and when the next look is, on a board of 140 columns."""

import isolation  # noqa: F401
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import test_board_regression as board_tests  # noqa: E402
from board_fakes import joined  # noqa: E402
from workshop.board import NOW, OPERATE  # noqa: E402
from workshop.engine_base import AFTER_MERGE_STEP  # noqa: E402


class Row(board_tests.Standing):
    def test_the_row_says_how_far_and_when(self):
        self.put(board_tests.make("1372", pipeline={"name": "x", "steps": [dict(AFTER_MERGE_STEP)]}, last=["after-merge", "LATER"], merged_by="me", deployed="prod", wake_at=self.now + 5 * 3600, data_wait="10 merged PRs | 3 of 10 PRs", pr="https://github.com/o/r/pull/1400"))
        for tab in (NOW, OPERATE):
            self.board.tab, self.board.shown = tab, True
            [row] = [line for line in joined(self.board.lines(139)).splitlines() if "r/1372" in line]  # what a screen of 140 columns draws
            self.assertIn("3 of 10", row)
            self.assertIn("5h", row)


if __name__ == "__main__":
    unittest.main()
