import isolation  # noqa: F401
import curses
import unittest

import test_board_log as log
from workshop.board import ANSWER


class StopPick(unittest.TestCase):
    setUp, stop, logged = log.Logged.setUp, log.Logged.stop, log.Logged.logged

    def test_the_first_row_of_an_unmarked_stop_card_logs_first(self):
        for key in (ANSWER, curses.KEY_DOWN, curses.KEY_UP, 10):
            self.board.press(key)
        self.assertEqual(self.logged("board_ask")[-1]["chose"], "first")


if __name__ == "__main__":
    unittest.main()
