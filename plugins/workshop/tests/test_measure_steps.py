"""A release step that only reads a figure waits for data: features/release_steps.md."""

import isolation  # noqa: F401
import contextlib
import io
import re
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import test_engine_landing as landing_tests  # noqa: E402
import test_live_check as live_tests  # noqa: E402
from workshop import acting, doctor, gate_background, operator, share, where  # noqa: E402
from workshop.boardview import FOR_DATA, data_line, heading  # noqa: E402
from workshop.engine_base import DAILY, FOLLOW_UP, MEASURE_STEP  # noqa: E402
from workshop.features import catch_up, principal_wait, release_steps  # noqa: E402
from workshop.launch import running  # noqa: E402
from workshop.prompts import __file__ as PROMPTS  # noqa: E402
from workshop.shell import ToolError  # noqa: E402
from workshop.tick import _advance_one  # noqa: E402

MEASURE = "- Measure: errors in the log. Aim: under 5. Ready: a week after the merge."
TWO = f"{MEASURE}\n- Measure: the wait. Aim: under 2 hours. Ready: after 10 runs."
SHORT = MEASURE_STEP["then"]["LATER"]["wait"]


class Measuring(unittest.TestCase):
    URL = landing_tests.Deploy.URL
    delivered, merged = landing_tests.Deploy.delivered, landing_tests.Deploy.merged

    def setUp(self):
        landing_tests.Deploy.setUp(self)
        self.now = [1000.0]
        self.engine.clock = lambda: self.now[0]
        self.engine.risk_for = lambda run: "high"
        self.session = [("s1", str(self.engine.store.root / "principal"))]
        patch = mock.patch.object(acting, "sessions", lambda: list(self.session))
        patch.start()
        self.addCleanup(patch.stop)

    def land(self, steps=MEASURE):
        self.merged("main", f"## Release steps\n\n{steps}")
        return self.engine.land(self.delivered())

    def look(self, run, verdict="LATER"):
        if run.phase != "prompted":
            self.now[0] = max(self.now[0], run.wake_at)
            run = self.engine.advance(run)
        (self.engine.store.files(run) / "measure.md").write_text(f"Looked.\n\nWAITS: 10 runs | 3 of 10\n\nVERDICT: {verdict}\n", encoding="utf-8")
        self.tools.statuses[run.step_agent] = "idle"
        return self.engine.advance(run)

    def figure(self, *words):
        with contextlib.redirect_stdout(io.StringIO()):
            release_steps.figure(self.engine, ["figure", "r/7", *words])
        return self.engine.store.load("r", "7")

    def events(self, kind):
        return [e for e in self.engine.store.history() if e.get("held_as", e["type"]) == kind]

    def test_a_run_of_measure_steps_waits_for_data_and_sends_the_person_nothing(self):
        for risk in ("low", "medium", "high", ""):
            with self.subTest(risk=risk):
                self.setUp()
                self.engine.risk_for = lambda run: risk
                run = self.land()
                self.assertEqual((run.current["id"], run.how, heading(run)), ("measure", "", FOR_DATA))
                self.assertEqual((self.events("wait"), [note for note in self.tools.notes if "needs you" in note]), ([], []))

    def test_the_form_in_the_prompts_is_a_measure_step_to_the_engine(self):
        forms = {found for path in Path(PROMPTS).parent.glob("*.md") for found in re.findall(r"`(Measure: [^`]*)`", path.read_text(encoding="utf-8"))}
        self.assertEqual(len(forms), 1, forms)
        self.assertEqual(self.land(f"- {forms.pop()}").current["id"], "measure")

    def test_the_look_is_given_the_steps_and_its_run_and_lists_name_the_figure(self):
        run = self.look(self.land())
        folder = self.engine.store.files(run)
        self.assertIn(MEASURE.removeprefix("- "), (folder / "prompt-measure-1.md").read_text(encoding="utf-8"))
        self.assertIn("waits for the figure from the Principal", where.text(run, folder))
        line = catch_up.waits({"ref": "r/7", "progress": "", "waiting_for": "the figure", "next_look": "noon"})
        self.assertNotIn("next look", line)
        self.assertIn("measure", share.STEPS)
        with mock.patch.object(doctor, "probe", lambda model, steps, token="": steps):
            self.assertIn("workshop.measure", str(list(doctor.models([], True))))

    def test_a_measure_step_with_no_aim_goes_to_the_gate(self):
        run = self.land("- Measure: errors in the log. Ready: Friday.")
        self.assertEqual((run.stands, run.current["id"]), ("wait", "release"))

    def test_the_looks_wait_6_hours_twice_then_a_day_and_hold_no_slot(self):
        run, waits = self.land(), []
        for _ in range(4):
            run = self.look(run)
            waits.append(run.wake_at - self.now[0])
            self.assertEqual((run.waits_for_data, running(self.engine)), (True, []))
        self.assertEqual(waits, [SHORT, SHORT, DAILY, DAILY])
        self.assertIn("10 runs", data_line(run, self.now[0]))

    def test_once_the_data_is_in_the_principal_hears_once_and_no_look_starts(self):
        run = self.look(self.land(), "READY")
        self.assertEqual((run.stands, heading(run), data_line(run, self.now[0])), ("working", FOR_DATA, "waits for the figure"))
        self.assertEqual(running(self.engine), [])
        started = len(self.tools.started)
        self.now[0] += 10 * DAILY
        _advance_one(self.engine, run)
        self.assertEqual(len(self.tools.started), started)
        [(_, said)] = list(principal_wait.logged(self.engine, self.engine.store.history(), ""))
        self.assertIn("errors in the log", said)
        self.assertIn("workshop figure r/7", said)
        [event] = self.events("data_in")
        self.assertEqual(principal_wait.told_of(self.engine, event, True), "")

    def test_a_figure_for_each_step_that_meets_its_aim_ends_the_run_at_any_risk(self):
        self.look(self.land(TWO), "READY")
        run = self.figure("3 errors", "met", "1 hour", "met")
        self.assertEqual((run.how, run.label), ("merged", "in prod"))
        [event] = self.events("figures")
        self.assertEqual([(one["figure"], one["met"]) for one in event["figures"]], [("3 errors", True), ("1 hour", True)])
        [comment] = [said for said in self.source.reports if "The Principal recorded" in said]
        self.assertIn("1 hour", comment)

    def test_a_missed_aim_stops_the_run_and_nothing_retries_it(self):
        self.look(self.land(), "READY")
        run = self.figure("30 errors", "missed")
        self.assertEqual((run.stands, heading(run)), ("stop", "Needs you"))
        for part in (FOLLOW_UP, "errors in the log", "under 5", "30 errors"):
            self.assertIn(part, run.reason)
        self.assertEqual(operator.stopped(run), "")

    def test_a_figure_is_refused_too_early_with_one_missing_or_from_a_run_agent(self):
        run = self.land(TWO)
        with self.assertRaisesRegex(ToolError, "no measure step whose data is in"):
            self.figure("3", "met", "1", "met")
        self.look(run, "READY")
        for words in ((), ("3", "met"), ("3", "met", "", "met"), ("3", "met", "1", "yes")):
            with self.subTest(words=words), self.assertRaisesRegex(ToolError, "Give each step its figure"):
                self.figure(*words)
        self.session = [("s2", str(self.tools.work))]
        with self.assertRaisesRegex(ToolError, "Only the Principal"):
            self.figure("3", "met", "1", "met")
        self.assertEqual(self.events("figures"), [])

    def test_a_run_with_both_kinds_waits_at_the_gate_first_and_then_for_data(self):
        for settle in ("person", "principal"):
            with self.subTest(settle):
                self.setUp()
                self.engine.risk_for = lambda run: "low"
                run = self.delivered()
                steps = f"- Refresh the data.\n{MEASURE}"
                (self.engine.store.files(run) / "build.md").write_text(f"## Release steps\n\n{steps}\n", encoding="utf-8")
                self.merged("main", f"## Release steps\n\n{steps}")
                run = self.engine.land(run)
                self.assertEqual((run.current["id"], (self.engine.store.files(run) / "release.md").read_text()), ("release", "# Release steps\n\n- Refresh the data.\n"))
                self.assertEqual(gate_background.release_steps(run, self.engine.store.files(run)), ["Release step 1: Refresh the data."])
                if settle == "person":
                    self.engine.approve(run)
                else:
                    with contextlib.redirect_stdout(io.StringIO()):
                        release_steps.prove(self.engine, ["prove", "r/7", "the table has 10 rows"])
                run = self.engine.store.load("r", "7")
                self.assertEqual((run.current["id"], run.how, heading(run)), ("measure", "", FOR_DATA))


class AfterLiveCheck(unittest.TestCase):
    URL = live_tests.Release.URL
    setUp, land, events, inside, one = live_tests.Release.setUp, live_tests.Release.land, live_tests.Release.events, live_tests.Release.inside, live_tests.Release.one

    def test_the_live_check_runs_first_and_the_measure_step_still_waits_after_it(self):
        run = self.land(f"{live_tests.LINE}\n{MEASURE}")
        self.assertEqual(run.current["id"], "live-check")
        self.inside(run)
        live_tests.advance_all(self.engine)
        run = self.engine.store.load("r", "7")
        self.assertEqual((run.current["id"], run.how), ("measure", ""))


if __name__ == "__main__":
    unittest.main()
