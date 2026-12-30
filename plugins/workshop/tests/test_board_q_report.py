"""With a report open over the list, `q` quits where the footer says `q quit`."""

import isolation  # noqa: F401
import unittest

from board_acceptance_world import NOW, WIDTH, World


class ReportQuit(World):
    def test_q_quits_where_the_footer_says_so(self):
        self.add("101", stands="stop", step=1, reason="Stuck.")
        board = self.board()
        board.tab, board.viewing = NOW, str(self.store.files(self.store.load("r", "101")) / "work-item.md")
        words = [span.text.strip() for span in board.buttons(WIDTH)]
        self.assertFalse("q quit" in words and board.press(ord("q"), WIDTH), "the footer says `q quit` and the board stays")
