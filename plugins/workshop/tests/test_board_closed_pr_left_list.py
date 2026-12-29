import isolation  # noqa: F401
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from workshop.backlog import SNAPSHOT
from workshop.board import Board
from workshop.store import Store
from board_fakes import pr

URL = "https://github.com/o/r/pull/7"


class ClosedPrLeftTheList(unittest.TestCase):
    """The PR read lists open and merged PRs only, so a closed one is gone from it."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.store = Store(Path(tmp.name))
        self.listed([pr(URL, mine=True, state="approved")])
        engine = mock.Mock(store=self.store, **{"queue_place.return_value": 0, "reviewable.return_value": False, "review_ready.return_value": False, "delivered.return_value": False, "handover.return_value": "", "budget.return_value": None})
        engine.throttle.hold_new.return_value = ""
        engine.throttle.pace.return_value = {"5h": (10, 3600)}
        self.board = Board(engine, {"repos": {}}, lambda: 500.0)

    def listed(self, items):
        self.store.write(SNAPSHOT, {"repos": {}, "prs": {"polled_at": 200.0, "error": "", "items": items}})

    def test_a_waiting_question_goes_once_its_closed_pr_has_left_the_list(self):
        self.board.moved[URL] = "def5678abc"
        self.listed([])
        self.board.seen = None
        self.board.reload()
        self.board.carry_on()
        self.assertIsNone(self.board.asking)


if __name__ == "__main__":
    unittest.main()
