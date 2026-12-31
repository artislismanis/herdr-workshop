"""A sweep has no work item, so its gate asks no source for a rating: features/question_guard.md."""

import isolation  # noqa: F401
import random
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from board_acceptance_world import Throttle  # noqa: E402
from test_typed_go import Typed  # noqa: E402
from workshop.features import question_guard  # noqa: E402
from workshop.shell import ToolError  # noqa: E402

SWEEP = "sweep-docs-20261227"
REF = f"r/{SWEEP}"
LINE = "Risk: none, as a sweep has no work item to rate."


class SweepRisk(Typed):
    def setUp(self):
        super().setUp()
        self.source.backlog = lambda **_: []
        patch = mock.patch.object(self.source, "labels", side_effect=ToolError("gh api failed: gh: Not Found (HTTP 404)"))
        self.labels = patch.start()
        self.addCleanup(patch.stop)

    def sweep(self, key=SWEEP, reason="File these?", **fields):
        return self.stop(key, stands="wait", step=1, reason=reason, sweeping="docs", **fields)

    def facts(self, run):
        engine = question_guard.Engine(mock.Mock(), self.store, lambda _: self.source, Throttle())
        return question_guard.gate_facts(engine, {"repos": {"r": {"path": "/r"}}}, run, question_guard.gate_row(engine, run))

    def approved(self, *argv):
        sent = []
        with mock.patch("workshop.engine.Engine.approve", lambda _, run, places="": sent.append(run.key) or run):
            err = self.run_main(*argv)[2]
        return sent, err

    def test_the_box_of_a_sweep_says_it_has_no_work_item_to_rate_and_its_click_settles_it(self):
        self.sweep()
        box = self.told(REF, "Go")
        self.assertIn(LINE, box[0].splitlines())
        self.assertIn(f"`workshop approve {REF}`", self.click(box, "Accept it"))
        click = question_guard.read_state(self.store, question_guard.file_of("gate", REF))
        self.assertIn(LINE, click["rated"])
        self.assertNotIn("gh api failed", click["rated"])
        self.assertEqual(self.approved(*self.line(f"Run `workshop approve {REF}` now")), ([SWEEP], ""))
        self.labels.assert_not_called()

    def test_the_click_on_a_sweep_with_a_saved_risk_holds_the_risk_that_its_box_says(self):
        self.sweep(risk="high")
        box = self.told(REF, "Go")
        self.assertIn("Risk: high.", box[0].splitlines())
        self.click(box, "Accept it")
        click = question_guard.read_state(self.store, question_guard.file_of("gate", REF))
        self.assertEqual(question_guard.risk_in(click), "high")
        self.assertEqual(self.approved(*self.line(f"Run `workshop approve {REF}` now")), ([SWEEP], ""))
        self.labels.assert_not_called()

    def test_a_typed_go_by_number_is_saved_on_a_sweep_with_a_saved_risk(self):
        self.sweep(risk="high")
        self.run_main("needs-you")
        self.assertEqual(self.line(self.type("approve 1")), ["approve", REF])

    def test_a_typed_go_on_a_sweep_gate_asks_for_no_labels_and_settles_it(self):
        self.sweep()
        self.assertEqual(self.line(self.type(f"approve {REF}")), ["approve", REF])
        self.assertEqual(self.approved("approve", REF), ([SWEEP], ""))
        self.labels.assert_not_called()

    def test_no_sweep_gate_asks_for_a_rating_and_reading_it_twice_gives_the_same_facts(self):
        rng = random.Random(1451)
        for n in range(100):
            key = f"sweep-docs-{n}"
            reason = " ".join(rng.choice(["File", "these?", "risk-high.", "Risk: low.", "a.b"]) for _ in range(rng.randint(1, 30)))
            run = self.sweep(key, reason, cell=rng.choice(["", "S-low", "L-high"]), pr=rng.choice(["", "https://github.com/o/r/pull/9"]))
            with self.subTest(n=n, reason=reason):
                first = self.facts(run)
                self.assertEqual(self.facts(run), first)
                self.assertEqual(question_guard.risk_in(first), run.cell.partition("-")[2] or "none, as a sweep has no work item to rate")
        self.labels.assert_not_called()

    def test_a_work_item_whose_labels_cant_be_read_still_says_why(self):
        run = self.stop("1", stands="wait", step=1, reason="Accept the plan?")
        self.assertEqual(question_guard.risk_in(self.facts(run)), "not known, as it can't be read: gh api failed: gh: Not Found (HTTP 404)")


del Typed  # or its own tests would run here too


if __name__ == "__main__":
    unittest.main()
