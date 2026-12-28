"""A write of `asks.json` right after the list is made is read next."""

import isolation  # noqa: F401
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from board_fakes import run  # noqa: E402
from test_board_scale import fake_engine  # noqa: E402
from workshop.board import Board  # noqa: E402
from workshop.features import asks  # noqa: E402
from workshop.store import Store, now  # noqa: E402

CARD = {"ask": "Which one?", "why_now": [], "options": [[1, "This"], [2, "That"]], "picked": 1, "why": "Checked.", "holds_up": "r/1 waits."}


class Late(unittest.TestCase):
    def test_a_question_asked_as_the_list_is_made_is_read_next(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        store = Store(Path(tmp.name))
        store.save(run("1", "stop", reason="Stuck 1"))
        board = Board(fake_engine(store), {"repos": {}}, lambda: 500.0)
        real = asks.listing

        def listing(engine, cfg, seen):
            found = real(engine, cfg, seen)
            state = store.read(asks.STATE)
            state["rows"]["ask|late"] = {"number": 90, "since": now(), "card": CARD}
            store.write(asks.STATE, state)
            os.utime(store.state_path(asks.STATE), ns=(2, 2))
            return found

        store.save(run("2", "stop", reason="Stuck 2"))
        os.utime(store.root / "runs", ns=(1, 1))
        with mock.patch.object(asks, "listing", listing):
            board.reload()
        board.reload()
        self.assertIn("Which one?", [one.ask for one in board.decisions])


if __name__ == "__main__":
    unittest.main()
