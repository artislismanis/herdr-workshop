import isolation  # noqa: F401
import curses
import random
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from workshop.short import Short  # noqa: E402
from workshop.stopcards import Ask  # noqa: E402
import test_board_keys as keys  # noqa: E402
import test_board_stop_card as stops  # noqa: E402
import test_board_walk as walks  # noqa: E402
from board_fakes import joined, texts  # noqa: E402

PICK = "Pick a row first, or type an answer."
EMPTY = "Type an answer first, or pick a row."
TALK_ROW = ("Talk", "talk", "")
TWO_ROWS = (("One", "retry", "1"), ("Two", "retry", "2"))


def card(options=TWO_ROWS, context=(), question="Which?", command="retry", **fields):
    return Ask("r/1", question, context, options, "Say", command, **fields)


class NoPick(unittest.TestCase):
    setUp, stopped_at = keys.Keys.setUp, stops.Stops.stopped_at

    def enter(self):
        """Whether `enter` started a command."""
        with mock.patch("workshop.board.threading.Thread") as thread:
            self.board.press(10)
        return thread.called or bool(self.board.pending)

    def down(self):
        self.board.press(curses.KEY_DOWN)

    def drop_from_d(self):
        self.stopped_at()
        self.board.press(ord("d"))

    def drop_from_drop_it(self):
        self.stopped_at()
        self.board.press(ord("a"))
        self.down()
        self.down()
        self.down()
        self.board.press(10)
        self.board.takes_enter_at = 0.0

    def test_enter_alone_drops_no_run(self):
        self.drop_from_d()
        self.assertFalse(self.enter())

    def test_the_drop_card_drops_once_you_pick_the_row_or_type_a_reason(self):
        for opened in (self.drop_from_d, self.drop_from_drop_it):
            for answer in (self.down, lambda: self.board.insert("Stale")):
                with self.subTest(opened.__name__):
                    self.setUp()
                    opened()
                    self.assertEqual((self.board.asking.command, self.board.choice), ("drop", None))
                    self.assertFalse(self.enter())
                    self.assertIn(PICK, joined(self.board.note(100)))
                    answer()
                    self.assertTrue(self.enter())

    def test_rows_nobody_advised_open_with_none_marked(self):
        self.board.begin_note(card((*TWO_ROWS, TALK_ROW)))
        self.assertIsNone(self.board.choice)
        rows = [line for line in self.board.note(100) if "One" in line.text or "Two" in line.text]
        self.assertEqual([(line.text, line.spans[0].style) for line in rows], [("   One", ""), ("   Two", "")])

    def test_a_recommended_row_or_the_only_row_opens_picked(self):
        for found in (card(recommended=True), card((TWO_ROWS[0], TALK_ROW))):
            self.board.begin_note(found)
            self.assertEqual(self.board.choice, 0)
            self.assertTrue(self.enter())
            self.board.pending.clear()

    def test_down_goes_to_the_first_row_and_a_number_picks_its_row(self):
        self.board.begin_note(card(counted=True))
        self.board.press(curses.KEY_UP)
        self.assertIsNone(self.board.choice)
        self.down()
        self.assertEqual(self.board.choice, 0)
        self.board.begin_note(card(counted=True))
        self.board.press(ord("2"))
        self.assertEqual(self.board.choice, 1)

    def test_an_empty_answer_says_why_nothing_was_sent(self):
        self.board.begin_note(card(recommended=True))
        self.down()
        self.down()
        self.board.press(ord(" "))
        self.assertFalse(self.enter())
        self.assertIn(EMPTY, joined(self.board.note(100)))

    def test_the_links_say_what_they_open(self):
        self.board.begin_note(card(links=(("report", "a"), ("diff", "b"), ("run", "c"))))
        text = joined(self.board.note(100))
        for words in ("^R opens the report", "^D opens the diff", "^G opens the run"):
            self.assertIn(words, text)

    def test_a_cut_line_of_background_ends_in_a_mark_at_57_columns(self):
        self.board.begin_note(card(context=("word " * 60,)))
        rows = [line for line in texts(self.board.note(57)) if "word" in line]
        self.assertEqual((len(rows), rows[-1][-1]), (2, "…"))
        self.assertLessEqual(max(map(len, rows)), 56)

    def test_enter_sends_nothing_without_a_picked_row_or_words(self):
        chance = random.Random(1677)
        keys = (10, 10, 10, curses.KEY_UP, curses.KEY_DOWN, ord("1"), ord("2"), ord("x"), ord(" "), 127, curses.KEY_LEFT, 21)
        for trial in range(300):
            rows = TWO_ROWS[: chance.randrange(3)]
            self.board.drafts.clear()
            self.board.begin_note(card((*rows, *[TALK_ROW] * chance.randrange(2)), recommended=chance.random() < 0.3, counted=chance.random() < 0.5, command=chance.choice(("retry", "drop"))))
            for _ in range(20):
                if not (asking := self.board.asking):
                    break
                choice, words = self.board.choice, self.board.typed.strip()
                key = chance.choice(keys)
                if key != 10:
                    self.board.press(key)
                elif choice is None or choice == len(asking.options) and not words:
                    self.assertFalse(self.enter(), (trial, choice, words))
                else:
                    self.enter()
                self.board.pending.clear()

    def test_what_is_kept_of_a_cut_line_ends_in_a_mark_at_any_size(self):
        chance = random.Random(1677)
        for trial in range(400):
            lines = [[f"w{n}x{i}" for i in range(chance.randrange(1, 40))] for n in range(chance.randrange(3, 7))]
            ask, first, second, *rest = [" ".join(line) for line in lines]
            below = tuple(rest)
            short = Short(ask, background=below, uncut=below[-1]) if below and chance.random() < 0.3 else None
            self.board.begin_note(card((("" + first, "retry", "1"), (second, "retry", "2")), below, ask, short=short))
            if chance.random() < 0.5:
                self.down()
            width, height = chance.randrange(30, 140), chance.choice((None, chance.randrange(1, 40)))
            drawn = texts(self.board.note(width, height))
            for n, words in enumerate(lines):
                rows = [row for row in drawn if any(word.strip("…").startswith(f"w{n}x") for word in row.split())]
                if rows and words[-1] not in rows[-1].split():
                    self.assertTrue(rows[-1].endswith("…"), (trial, width, height, rows))


class Walking(walks.Walked):
    def test_s_and_z_leave_a_card_with_no_row_picked(self):
        for key, then in (("s", "r/102"), ("z", "r/101")):
            with self.subTest(key):
                self.setUp()
                self.asked("101", "102", reason="build committed what looks like a secret: .env.", stands="stop", step=1)
                board = self.walking()
                self.assertIsNone(board.choice)
                self.press(board, key)
                self.assertEqual((self.on(board), board.pending), (then, []))


if __name__ == "__main__":
    unittest.main()
