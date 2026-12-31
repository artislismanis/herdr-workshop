import isolation  # noqa: F401
import random
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from workshop.backlog import SNAPSHOT
from workshop.board import Board
from workshop.prs import MINE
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

    def test_a_missing_pr_is_not_over_after_a_failed_read(self):
        self.store.write(SNAPSHOT, {"repos": {}, "prs": {"polled_at": 200.0, "error": "gh failed", "items": []}})
        self.board.reload()
        self.assertFalse(self.board.ended(URL))

    def test_no_full_list_or_failed_read_makes_a_missing_pr_over(self):
        seeded = random.Random(1681)
        for case in range(300):
            error = seeded.choice(("", "gh failed"))
            mine = seeded.randint(0 if error else MINE, MINE + 5)
            items = [pr(f"https://github.com/o/r/pull/{n}", mine=True, state=seeded.choice(("approved", "draft", "closed"))) for n in range(100, 100 + mine)]
            items += [pr(f"https://github.com/o/r/pull/{n}", mine=seeded.random() < 0.5, state="merged") for n in range(200, 200 + seeded.randint(0, 5))]
            items += [pr(f"https://github.com/o/r/pull/{n}", mine=False) for n in range(300, 300 + seeded.randint(0, 30))]
            seeded.shuffle(items)
            self.store.write(SNAPSHOT, {"repos": {}, "prs": {"polled_at": seeded.choice((0, 200.0)), "error": error, "items": items}})
            self.board.seen = None
            self.board.reload()
            with self.subTest(case=case, mine=mine, error=error):
                self.assertFalse(self.board.ended(URL))


if __name__ == "__main__":
    unittest.main()
