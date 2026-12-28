"""A suggestion answered by keys on a real board, in a window of any height: features/other_comments.md."""

import isolation  # noqa: F401
import unittest

from board_acceptance_world import NOW, WIDTH, WORK_ITEM, World
from workshop.features import other_comments

BUILD = next(at for at, step in enumerate(WORK_ITEM["steps"]) if step["id"] == "build")
SUM = "Check the empty case first, as the loop never runs on it and the total then stays unset. The summary page breaks when somebody opens it with no entries. Keep every old entry in place."


class SuggestionKeys(World):
    def setUp(self):
        super().setUp()
        self.run_ = self.add("101", step=BUILD)
        self.suggest(SUM)

    def suggest(self, words):
        entry = {"repo": "r", "key": "101", "who": "ann", "url": "https://x.test/C1", "me": "me", "sum": words, "state": "open", "tries": 0, "found": self.at(1)}
        self.store.write(other_comments.STATE, {"comments": {"r/101|C1": entry}})

    def brief(self):
        return (self.store.files(self.run_) / "work-item.md").read_text(encoding="utf-8")

    def rows_of(self, board):
        board.reload()
        return [line.ref for line in self.listing(board, NOW) if line.ref and line.ref[0] == "#ask"]

    def opened(self, width=WIDTH):
        board = self.board()
        [board.picked] = self.rows_of(board)
        board.press(ord("a"), width)
        self.assertIsNotNone(board.asking)
        return board

    @staticmethod
    def text(lines):
        return " ".join(" ".join(line.text for line in lines).split())

    def answer(self, digit):
        board = self.opened()
        board.press(ord(digit), WIDTH)
        board.press(10, WIDTH)
        self.finish(board)
        self.assertEqual(self.rows_of(board), [])

    def test_a_then_1_then_enter_adds_the_sum_up(self):
        self.assertNotIn(SUM, self.brief())
        self.answer("1")
        self.assertIn("## A suggestion me took", self.brief())
        self.assertEqual(self.brief().count(SUM), 1)
        self.assertEqual([one["by"] for one in self.store.load("r", "101").guidance], [other_comments.note.TAKEN])

    def test_a_then_2_then_enter_adds_nothing(self):
        before = self.brief()
        self.answer("2")
        self.assertEqual((self.brief(), self.store.load("r", "101").guidance), (before, []))

    def test_a_short_window_drops_other_rows_before_the_sum_up(self):
        (self.store.files(self.run_) / "work-item.md").write_text(f"# 101: {' '.join(['long'] * 90)}\n", encoding="utf-8")
        for width, height in ((120, 8), (80, 8), (50, 10)):
            with self.subTest(width=width, height=height):
                lines = self.opened(width).note(width, height)
                self.assertEqual(len(lines), height)
                self.assertIn(SUM, self.text(lines))
                self.assertIn("› 1. Add it", self.text(lines))

    def test_a_card_that_cant_hold_the_whole_sum_up_says_so(self):
        cut = "too short for the whole sum-up"
        self.assertNotIn(cut, self.text(self.opened().note(WIDTH, 8)))
        self.assertIn(cut, self.text(self.opened().note(WIDTH, 2)))
        self.assertEqual(self.opened().note(WIDTH, 0), [])
        self.suggest("x" * 6000)
        lines = self.opened().note(WIDTH, 15)
        self.assertEqual(len(lines), 15)
        self.assertIn(cut, lines[-1].text)


if __name__ == "__main__":
    unittest.main()
