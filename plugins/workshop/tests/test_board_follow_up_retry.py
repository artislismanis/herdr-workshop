"""A read that fails waits before its next try, also while a next question is due."""

import isolation  # noqa: F401
import unittest

from workshop.features import board_errors  # noqa: E402
from test_board_reads_aside import World  # noqa: E402


class FollowUp(World):
    def test_a_next_question_does_not_read_again_before_the_wait_ends(self):
        self.board.follow = {"r/1": None}
        self.store.path("r", "9").write_text('{"format": 99}', encoding="utf-8")  # a newer format still fails a read
        self.touched(self.store.root / "runs")
        for _ in range(5):
            self.board.carry_on()
        self.assertEqual(self.store.read(board_errors.FILE)["errors"][0]["count"], 1)
        self.assertEqual(self.board.follow, {"r/1": None})


if __name__ == "__main__":
    unittest.main()
