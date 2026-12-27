import isolation  # noqa: F401
import collections
import curses
import tempfile
import unittest
from pathlib import Path

from workshop.board import ESCAPE, Ask, Board  # noqa: E402
from workshop.store import Store  # noqa: E402
from board_fakes import run  # noqa: E402
from test_board_keys import Screen  # noqa: E402
from test_board_scale import fake_engine  # noqa: E402

BROAD = 170


class PanelClickWithACard(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        store = Store(Path(tmp.name))
        store.save(run("1", "stop", reason="Stuck"))
        files = store.files(run("1"))
        for name in ("verify.md", "verify-1.md"):
            (files / name).write_text("The review\n", encoding="utf-8")
        self.report = str(files / "verify.md")
        self.board = Board(fake_engine(store), {"repos": {}}, lambda: 500.0)
        self.board.picked = ("r", "1")
        self.card = Ask("r/1", "Which?", (), (), "Your answer", "answer")
        self.board.begin_note(self.card)

    def click(self, action):
        self.board.draw(Screen(BROAD), collections.defaultdict(int))
        at = next((left, top) for top, left, right, found in self.board.regions if found == action)
        for state in (curses.BUTTON1_PRESSED, curses.BUTTON1_RELEASED):
            self.board.mouse(*at, state, BROAD - 1)

    def test_older_reports_never_types_into_the_card(self):
        self.board.unfolded = ("r", "1")
        self.click(f"key:{ord('e')}")
        self.assertEqual(self.board.typed, "")

    def test_esc_close_never_closes_the_card(self):
        self.board.looking, self.board.viewing = True, self.report
        self.click(f"key:{ESCAPE}")
        self.assertIs(self.board.asking, self.card)


if __name__ == "__main__":
    unittest.main()
