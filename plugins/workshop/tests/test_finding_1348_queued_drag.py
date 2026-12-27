import isolation  # noqa: F401
import collections
import curses
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from workshop import board as boards  # noqa: E402
from workshop.board import Board  # noqa: E402
from workshop.store import Store  # noqa: E402
from board_fakes import run  # noqa: E402
from test_board_keys import Screen  # noqa: E402
from test_board_scale import fake_engine  # noqa: E402

BROAD = 170


class Left(Exception):
    pass


class Terminal(Screen):
    """A wait on an empty queue takes the next step, and the board is left after the last."""

    def __init__(self, *steps):
        super().__init__(BROAD)
        self.steps, self.waiting, self.delay, self.event = list(steps), [], 1000, None

    def timeout(self, delay):
        self.delay = delay

    def getch(self):
        if not self.waiting and self.delay == 1000:
            if not self.steps:
                raise Left
            self.steps.pop(0)()
        if not self.waiting:
            return curses.ERR
        self.event = self.waiting.pop(0)
        return curses.KEY_MOUSE

    def getmouse(self):
        x, y, state = self.event
        return 0, x, y, 0, state


class QueuedDrag(unittest.TestCase):
    def test_a_drag_made_while_reload_runs_copies_what_was_on_screen(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        store = Store(Path(tmp.name))
        for key in ("1", "2", "3", "4"):
            store.save(run(key, "stop", reason=f"Stuck {key}"))
        board = Board(fake_engine(store), {"repos": {}}, lambda: 500.0)
        real, pending, seen = board.reload, [], []

        def step():
            store.save(run("1", "working"))
            board.seen = None
            pending.append(True)

        def reload():
            found = real()
            if pending:
                pending.clear()
                y = next(top for top, _, _, action in board.regions if action == ("r", "3"))
                seen.append(board.row_text(y, 0, 31))
                terminal.waiting += [(0, y, curses.BUTTON1_PRESSED), (30, y, curses.REPORT_MOUSE_POSITION), (30, y, curses.BUTTON1_RELEASED)]
            return found

        terminal = Terminal(step)
        with mock.patch.object(boards.curses, "curs_set"), mock.patch.object(boards.curses, "mousemask"), mock.patch.object(boards.curses, "mouseinterval"), mock.patch.object(boards.curses, "getmouse", terminal.getmouse), mock.patch.object(boards, "sys"), mock.patch.object(board, "colours", return_value=collections.defaultdict(int)), mock.patch.object(board, "reload", reload):
            with self.assertRaises(Left):
                board.loop(terminal)
        board.engine.tools.copy.assert_called_once_with(seen[0])


if __name__ == "__main__":
    unittest.main()
