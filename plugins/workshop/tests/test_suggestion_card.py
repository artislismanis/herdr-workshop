"""The card a key on the board opens holds the whole sum-up: features/other_comments.md."""

import isolation  # noqa: F401
import unittest

from board_acceptance_world import NOW, STEPS, WORK_ITEM, World
from workshop.features import other_comments

BUILD = next(at for at, step in enumerate(WORK_ITEM["steps"]) if step["id"] == "build")
SUM = "Check the empty input path, because the loop body never executes there and leaves the running total undefined. Afterwards, downstream rendering crashes whenever somebody opens the summary page without recorded entries. Delete nothing meanwhile."


class SuggestionCard(World):
    def test_the_card_holds_the_whole_sum_up(self):
        self.assertEqual(other_comments._judged(SUM, "")[0], "useful")
        self.add("101", step=BUILD)
        entry = {"repo": "r", "key": "101", "who": "ann", "url": "https://github.com/o/r/issues/101#issuecomment-1", "me": "me", "sum": SUM, "state": "open", "tries": 0, "found": self.at(1)}
        self.store.write(other_comments.STATE, {"comments": {"r/101|C1": entry}})
        board = self.board()
        board.reload()
        ref = next(line.ref for line in self.listing(board, NOW) if line.ref and line.ref[0] == "#ask")
        for width in (80, 120):
            with self.subTest(width=width):
                board.picked = ref
                board.press(ord("a"), width)
                self.assertIn(SUM, " ".join(" ".join(line.text for line in board.note(width)).split()))
                board.press(27, width)


if __name__ == "__main__":
    unittest.main()
