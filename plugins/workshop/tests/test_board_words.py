"""What the figures and keys at the foot of the board say, at full width and at 57 columns."""

import isolation  # noqa: F401
import collections
import curses
import dataclasses
import random
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import test_board_keys as keys  # noqa: E402
from board_fakes import joined, run  # noqa: E402
from workshop.board import DELIVERY, TOP, fold  # noqa: E402
from workshop.boardview import Line, Span, columns, usage_view  # noqa: E402
from workshop.features.github_limit import FILE as LIMIT  # noqa: E402
from workshop.store import HERDR  # noqa: E402

LIMITS = {"5h": (10, 3600), "7d": (20, 3 * 86400)}
PLAN = "plan 5h 10% (1h0m), week 20% (3d0h)"
CALM = {"cpu": 10, "cores": 8, "ram": 20, "memory": 31.4}
LOADED = {"r": {"polled_at": 200.0, "error": "", "items": []}}
PRS = {"polled_at": 440.0, "error": "", "items": []}
HELD = "the 5h window is at 92%, so no new agent step starts until it resets at 18:40"
TEXTS = ("", " ", "   ", "a", "ab ", " cd", "   held: ", "until 18:40, when the window resets", "日本語", " 日本 ", "e\u0301", "x" * 30, "plugins/workshop/workshop/board.py")


class Short(keys.Reach):
    """A window of `rows` rows, which refuses a row outside it as curses does."""

    def __init__(self, rows, width=57):
        super().__init__(width)
        self.rows = rows

    def getmaxyx(self):
        return self.rows, self.width

    def addnstr(self, y, x, text, size, attr):
        if not 0 <= y < self.rows:
            raise curses.error(f"row {y} is outside the window")
        super().addnstr(y, x, text, size, attr)


def parts_of(line):
    parts = [[]]
    for span in line.spans:
        parts[-1].append(span)
        if not span.text.strip():
            parts.append([])
    return [part for part in parts if part]


def size_of(part):
    return columns("".join(span.text for span in part).rstrip())


def fold_before(line, width):
    """A `fold` that never breaks a part, to compare with."""
    rows, row, used = [], [], 0
    for part in parts_of(line):
        if row and used + size_of(part) > width:
            rows.append(row)
            row, used = [], 0
        row += part
        used += columns("".join(span.text for span in part))
    found = []
    for spans in [*rows, row]:
        while spans and not spans[-1].text.strip():
            spans = spans[:-1]
        found.append(Line(spans))
    return found


def made_up():
    """Lines and widths from a fixed seed, so each run checks the same cases."""
    pick = random.Random(1696)
    for _ in range(4000):
        spans = [Span(pick.choice(TEXTS), pick.choice(("", "dim", "yellow")), pick.choice(("", "", "", "filter:r", "key:97"))) for _ in range(pick.randint(0, 7))]
        yield Line(spans), pick.randint(2, pick.choice((8, 40, 120)))


def letters(lines):
    return [(letter, span.style, span.action) for line in lines for span in line.spans for letter in span.text if not letter.isspace()]


class Fold(unittest.TestCase):
    def rows(self, width, *texts):
        return [row.text for row in fold(Line([Span(text) for text in texts]), width)]

    def test_a_wide_part_breaks_at_its_spaces(self):
        self.assertEqual(self.rows(9, "one two three four"), ["one two", "three", "four"])

    def test_two_spans_with_no_space_between_are_one_word(self):
        self.assertEqual(self.rows(5, "ab ", "cd", "ef"), ["ab", "cdef"])

    def test_the_first_row_of_a_wide_part_keeps_its_spaces_and_starts_a_row(self):
        self.assertEqual(self.rows(10, "ab", " ", "   held: cd ef"), ["ab", "   held:", "cd ef"])

    def test_a_word_wider_than_the_row_goes_on_in_the_next(self):
        self.assertEqual(self.rows(4, "abcdefghij"), ["abcd", "efgh", "ij"])

    def test_wide_letters_break_by_columns(self):
        self.assertEqual(self.rows(5, "日本語日本"), ["日本", "語日", "本"])

    def test_a_blank_gap_adds_no_empty_row(self):
        for texts in ((" ", "abcde"), ("abcde", " ", ""), ("abcde", "  ", " ", "fg"), ("abcde", " ", " ")):
            with self.subTest(texts=texts):
                self.assertTrue(all(row.strip() for row in self.rows(5, *texts)))

    def test_a_line_with_no_text_is_one_empty_row(self):
        for texts in ((), ("",), ("   ",), (" ", "      ")):
            with self.subTest(texts=texts):
                self.assertEqual(self.rows(3, *texts), [""])

    def test_a_width_of_one_or_none_ends(self):
        for width in (1, 0):
            with self.subTest(width=width):
                self.assertEqual(self.rows(width, "a日 b"), ["a", "日", "b"])

    def test_a_key_button_is_never_broken(self):
        rows = fold(Line([Span(" a answer ", "button", "key:97"), Span(" "), Span(" d drop ", "button", "key:100")]), 5)
        self.assertEqual([row.spans for row in rows], [[Span(" a answer ", "button", "key:97")], [Span(" d drop ", "button", "key:100")]])

    def test_no_row_is_too_wide_but_that_of_a_wide_key(self):
        for line, width in made_up():
            for row in fold(line, width):
                if size_of(row.spans) > width:
                    (button,) = [span for span in row.spans if span.text.strip()]
                    self.assertTrue(button.action.startswith("key:") and columns(button.text.rstrip()) > width, (line, width, row))

    def test_no_character_but_spaces_is_lost_or_moved(self):
        for line, width in made_up():
            self.assertEqual(letters(fold(line, width)), letters([line]), (line, width))

    def test_no_row_is_empty_where_the_line_has_text(self):
        for line, width in made_up():
            rows = fold(line, width)
            self.assertTrue(all(row.text.strip() for row in rows) if line.text.strip() else [row.text for row in rows] == [""], (line, width, rows))

    def test_parts_that_fit_fold_as_before(self):
        fitting = [(line, width) for line, width in made_up() if all(size_of(part) <= width for part in parts_of(line))]
        self.assertGreater(len(fitting), 1000)
        for line, width in fitting:
            self.assertEqual(fold(line, width), [row for row in fold_before(line, width) if row.spans] or [Line([])], (line, width))


class Words(unittest.TestCase):
    def setUp(self):
        keys.Keys.setUp(self)
        self.board.engine.throttle.pace.return_value = LIMITS
        self.board.meter = mock.Mock(**{"read.return_value": CALM})
        self.board.snapshot = {"repos": LOADED, "prs": PRS}

    def painted(self, width=57, phone=True):
        """The rows under the keys. By default, a phone of 57 columns."""
        self.board.phone = phone
        screen = keys.Reach(width)
        self.board.draw(screen, collections.defaultdict(int))
        self.assertLess(screen.reach, width)
        rows = ["".join(text for _, text in self.board.painted[y]) for y in sorted(self.board.painted)]
        first = next(i for i, row in enumerate(rows) if " 5h " in row)
        return rows[first:]

    def footer(self):
        return [span.text.strip() for span in self.board.footer(200).spans if span.text.strip()]

    def test_the_status_line_names_the_plan_and_the_week(self):
        said = self.board.status().text
        self.assertEqual(said, f" {PLAN}  CPU 10% of 8  RAM 20% of 31G   backlogs updated 5m ago, PRs updated 1m ago")

    def test_the_usage_tab_says_the_pace_lasts_to_the_reset(self):
        text = joined(usage_view([], [], None, 0.0, 160, {"5h": (6.0, 4.6 * 3600), "7d": (24.0, 4 * 86400)}))
        self.assertIn("at this pace: 75% lasts to the reset\n", text)
        self.assertIn("at this pace: 56% lasts to the reset, 44% spare", text)

    def test_on_a_phone_all_well_is_one_row_of_plan_limits(self):
        self.assertEqual(self.painted(), [f" {PLAN}"])

    def test_on_a_phone_only_a_high_figure_of_the_machine_shows(self):
        for high, calm in (("cpu", "RAM"), ("ram", "CPU")):
            for value in (80, 95):
                with self.subTest(high=high, value=value):
                    self.board.meter.read.return_value = CALM | {high: value}
                    said = " ".join(self.painted())
                    self.assertIn(f"{high.upper()} {value}%", said)
                    self.assertNotIn(calm, said)

    def test_on_a_phone_only_a_failed_list_has_its_age(self):
        for failed, other, age in (("backlogs", "PRs", "backlogs updated 5m ago"), ("PRs", "backlogs", "PRs updated 1m ago")):
            with self.subTest(failed=failed):
                bad = {"error": "boom"}
                self.board.snapshot = {"repos": {"r": LOADED["r"] | (bad if failed == "backlogs" else {})}, "prs": PRS | (bad if failed == "PRs" else {})}
                said = " ".join(self.painted())
                self.assertIn(age, said)
                self.assertNotIn(f"{other} updated", said)

    def test_on_a_phone_an_empty_snapshot_says_not_updated_yet(self):
        self.board.snapshot = {"repos": {}}
        self.assertIn("not updated yet", " ".join(self.painted()))

    def test_on_a_phone_a_failed_update_and_a_held_queue_both_show_whole(self):
        self.board.snapshot = {"repos": {"a-long-repo-name": LOADED["r"] | {"error": "boom"}}, "prs": PRS}
        self.board.engine.throttle.hold_new.return_value = "the 5h limit is nearly used"
        said = [row.strip() for row in self.painted()]
        self.assertIn("couldn't update a-long-repo-name's backlog", said)
        self.assertIn("held: the 5h limit is nearly used", said)

    def test_at_full_width_two_warnings_wrap_together(self):
        self.board.snapshot = {"repos": {"a-long-repo-name": LOADED["r"] | {"error": "boom"}}, "prs": PRS}
        self.board.engine.throttle.hold_new.return_value = "the 5h limit is nearly used"
        said = [row.strip() for row in self.painted(160, phone=False)]
        self.assertEqual(said[1], "couldn't update a-long-repo-name's backlog   held: the 5h limit is nearly used")

    def test_on_a_phone_a_long_held_reason_is_there_in_full(self):
        self.board.engine.throttle.hold_new.return_value = HELD
        said = self.painted()
        self.assertGreater(len(said), 2)
        self.assertIn(f"held: {HELD}", " ".join(" ".join(said).split()))
        self.assertLessEqual(max(columns(row.rstrip()) for row in said), 56)

    def test_at_80_columns_a_failed_update_and_a_long_held_reason_are_there_in_full(self):
        self.board.snapshot = {"repos": {"a-long-repo-name": LOADED["r"] | {"error": "boom"}}, "prs": PRS}
        self.board.engine.throttle.hold_new.return_value = HELD
        said = self.painted(80, phone=False)
        text = " ".join(" ".join(said).split())
        self.assertIn("couldn't update a-long-repo-name's backlog", text)
        self.assertIn(f"held: {HELD}", text)
        self.assertLessEqual(max(columns(row.rstrip()) for row in said), 79)

    def test_a_short_window_drops_status_rows_from_the_end(self):
        self.board.snapshot = {"repos": {"r": LOADED["r"] | {"error": "boom"}}, "prs": PRS}
        self.board.engine.throttle.hold_new.return_value = HELD
        self.store.write(LIMIT, {"hold": {"latest": 3600}})
        self.store.write(HERDR, {"reason": "down"})
        self.store.write("workshop-update.json", {"missing": ["Fix"]})
        self.board.reopen = self.board.phone = True
        status = [row.text for row in fold(self.board.status(), 56)]
        for warning in ("hourly limit", "couldn't update", "held:", "herdr isn't answering", "1 behind", "quit and reopen"):
            self.assertIn(warning, " ".join(" ".join(status).split()))
        for rows in range(3, 16):
            with self.subTest(rows=rows):
                self.board.draw(Short(rows), collections.defaultdict(int))
                drawn = {y: "".join(text for _, text in row) for y, row in self.board.painted.items()}
                kept = max(min(rows - TOP - 5, len(status)), 1)
                self.assertEqual([drawn[y] for y in range(rows - kept, rows)], status[:kept])
                self.assertNotIn(drawn[TOP], status)

    def test_the_footer_says_chat_and_as_a_list(self):
        said = self.footer()
        self.assertIn("L chat", said)
        self.assertIn("s as a list", said)

    def test_drop_is_the_last_key_in_the_list_and_in_an_open_run(self):
        for fields, first in ((dict(stands="stop"), "a answer"), (dict(your_turn=True), None), (dict(pipeline={"name": "x", "steps": [{"id": "measure", "kind": "agent"}]}), "n look now")):
            self.store.save(dataclasses.replace(run("1", pane="w1:p1"), **fields))
            self.board.seen = None
            self.board.reload()
            for opened in (("r", "1"),) if "pipeline" in fields else (None, ("r", "1")):  # no list has a row for a run waiting for data
                with self.subTest(fields=fields, opened=bool(opened)):
                    self.board.tab, self.board.open, self.board.picked = DELIVERY, opened, ("r", "1")
                    said = self.footer()
                    self.assertEqual(said[-1], "d drop")
                    if first:
                        self.assertEqual(said[: 2 if opened else 1], ["esc back", first] if opened else [first])
                    if not opened and fields != dict(stands="stop"):
                        self.assertNotIn("tab switch", said)
                        self.assertNotIn("enter open", said)


if __name__ == "__main__":
    unittest.main()
