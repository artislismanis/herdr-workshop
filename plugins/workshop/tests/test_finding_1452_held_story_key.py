"""A click acts on what was pressed, even if the list moves: docs/reference/board.md."""

import isolation  # noqa: F401
import unittest

from test_board_click import Case  # noqa: E402


class HeldStoryKey(Case):
    def test_a_key_held_in_an_open_story_acts_while_its_row_is_listed(self):
        for name in ("plan.md", "plan-1.md"):
            (self.store.files(self.store.all()[0]) / name).write_text("The plan\n", encoding="utf-8")
        self.draw()
        self.board.unfolded = self.shown()

        self.held_over(f"key:{ord('e')}", lambda: self.stop("0"))

        self.assertTrue(self.board.earlier)


if __name__ == "__main__":
    unittest.main()
