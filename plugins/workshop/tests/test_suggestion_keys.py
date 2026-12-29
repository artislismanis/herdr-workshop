"""A suggestion answered by keys on a real board, in a window of any height: features/other_comments.md."""

import isolation  # noqa: F401
import curses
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
                board = self.opened(width)
                board.press(curses.KEY_DOWN, width)
                lines = board.note(width, height)
                self.assertEqual(len(lines), height)
                self.assertIn(SUM, self.text(lines))
                self.assertIn("› 1. Add it", self.text(lines))

    def test_a_card_with_no_room_for_the_whole_sum_up_takes_no_yes_and_says_where_to_read_it(self):
        before = self.brief()
        for width, height in ((WIDTH, 2), (WIDTH, 0), (50, 5), (22, 40)):
            for keys in ("1", "yes"):
                with self.subTest(width=width, height=height, keys=keys):
                    board = self.opened(width)
                    lines = board.note(width, height)
                    self.assertLessEqual(len(lines), height)
                    if height:
                        self.assertIn("this card takes no yes", self.text(lines))
                        self.assertIn("read it with `workshop needs-you`", self.text(lines))
                    for key in keys:
                        board.press(ord(key), width)
                    board.press(10, width)
                    self.finish(board)
                    self.assertIsNotNone(board.asking)
                    self.assertEqual((self.brief(), len(self.rows_of(board))), (before, 1))
        board = self.opened()
        board.note(WIDTH, 2)
        board.note(WIDTH, 30)  # the window grew
        board.press(ord("1"), WIDTH)
        board.press(10, WIDTH)
        self.finish(board)
        self.assertIn(SUM, self.brief())

    def test_a_card_with_no_room_still_takes_a_no(self):
        board = self.opened()
        board.note(WIDTH, 2)
        board.press(ord("2"), WIDTH)
        board.press(10, WIDTH)
        self.finish(board)
        self.assertEqual(self.rows_of(board), [])
        self.assertNotIn(SUM, self.brief())


if __name__ == "__main__":
    unittest.main()
