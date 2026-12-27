"""A click acts on what was pressed, even if the list moves: docs/reference/board.md."""

import isolation  # noqa: F401
import unittest

from test_board_click import Case, run  # noqa: E402


class HeldKeyFullPage(Case):
    def test_a_key_held_in_the_full_page_of_a_working_run_acts_though_the_run_stops_first(self):
        for name in ("plan.md", "plan-1.md"):
            (self.store.files(run("1")) / name).write_text("The plan\n", encoding="utf-8")
        self.stop("1", "working")
        self.reread()
        self.board.picked = self.board.open = ("r", "1")

        self.held_over(f"key:{ord('e')}", lambda: self.stop("1"))

        self.assertTrue(self.board.earlier)


if __name__ == "__main__":
    unittest.main()
