"""What the figures and keys at the foot of the board say, at full width and at 57 columns."""

import isolation  # noqa: F401
import collections
import dataclasses
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import test_board_keys as keys  # noqa: E402
from board_fakes import joined, run  # noqa: E402
from workshop.board import DELIVERY  # noqa: E402
from workshop.boardview import usage_view  # noqa: E402

LIMITS = {"5h": (10, 3600), "7d": (20, 3 * 86400)}
PLAN = "plan 5h 10% (1h0m), week 20% (3d0h)"
CALM = {"cpu": 10, "cores": 8, "ram": 20, "memory": 31.4}
LOADED = {"r": {"polled_at": 200.0, "error": "", "items": []}}
PRS = {"polled_at": 440.0, "error": "", "items": []}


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
