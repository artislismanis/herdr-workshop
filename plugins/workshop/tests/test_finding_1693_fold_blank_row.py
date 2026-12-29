"""A gap that falls past the edge adds no empty row under the status line."""

import isolation  # noqa: F401
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from workshop.board import fold  # noqa: E402
from workshop.boardview import Line, Span  # noqa: E402


class NoBlankRow(unittest.TestCase):
    def test_a_gap_past_the_edge_adds_no_empty_row(self):
        rows = fold(Line([Span("abcde"), Span(" "), Span("")]), 5)
        self.assertEqual([row.text for row in rows], ["abcde"])


if __name__ == "__main__":
    unittest.main()
