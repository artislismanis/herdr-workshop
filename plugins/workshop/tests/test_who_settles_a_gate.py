"""Each reason that keeps the Principal from a gate after the merge, and what a drop there ends: features/release_steps.md."""

import isolation  # noqa: F401
import contextlib
import io
import json
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import test_live_check as live_tests  # noqa: E402
import test_principal_settles as settles  # noqa: E402
from workshop import livecheck, owners  # noqa: E402
from workshop.boardview import full_pile, heading  # noqa: E402
from workshop.engine_base import LIVE_CHECK_STEP, PROD_CHECK  # noqa: E402
from workshop.features import hold, principal_wait, status  # noqa: E402
from workshop.shell import ToolError  # noqa: E402
from workshop.sources import WorkItem  # noqa: E402

MEASURE = "- Measure: errors in the log. Aim: under 5. Ready: a week after the merge."


class Table(unittest.TestCase):
    URL = settles.Gates.URL
    delivered, merged, setUp, write = settles.Gates.delivered, settles.Gates.merged, settles.Gates.setUp, settles.Gates.write
    at_release, at_checks, prove, saved, events = settles.Gates.at_release, settles.Gates.at_checks, settles.Gates.prove, settles.Gates.saved, settles.Gates.events

    def opened(self, risk="low", steps=settles.STEPS):
        self.risk = risk
        return self.at_release(steps)

    def held(self):
        self.opened()
        hold.hold(self.engine, ["hold", "r/7", "wait", "for", "ann"])

    def refused(self, run):
        self.engine.retry(self.engine.reject(run, "The key rotation broke prod."))

    def failed_live_check(self):
        run = self.delivered()
        run.pipeline["steps"].append(dict(LIVE_CHECK_STEP))
        run.step, run.stands = len(run.pipeline["steps"]) - 1, "working"
        run.reopen()
        self.write(run, "build.md", f"## Release steps\n\n{settles.STEPS}\n")
        where = livecheck.folder(self.engine.store, "r", "7")
        where.mkdir(parents=True)
        (where / "check.json").write_text(json.dumps({"line": live_tests.LINE, "repo": "scratch", "recipe": "checks/split.md", "budget": 2.5, "commit": "abc", "installed": "abc", "by_hand": settles.STEPS.splitlines()}), encoding="utf-8")
        self.engine._live_done(run, run.current)  # no run was started inside

    def unstarted_live_check(self):
        line = live_tests.LINE
        self.source.get = lambda key: WorkItem(key, "Title", f"## Release steps\n\n{line}", description=f"## Release steps\n\n{line}")
        run = self.opened(steps=line)
        self.assertIn("did not start", (self.engine.store.files(run) / "release.md").read_text(encoding="utf-8"))

    def edited(self):
        self.source.guard_reason = "eve changed it."
        self.opened()

    def risen(self):
        self.opened()
        self.risk = "medium"
        with self.assertRaises(ToolError):
            self.prove("a", "b")

    def before(self):
        run = self.opened()
        run.gate_read = {}
        self.engine.save(run)

    def unread(self):
        run = self.delivered()
        self.merged("main", f"## Release steps\n\n{settles.STEPS}")
        self.engine.land(run)

    def changed(self, act, *changes):
        """Each change comes after a refusal, as the Principal reads why and then lifts it."""
        act()
        for change in changes:
            with self.assertRaises(ToolError):
                self.prove("a", "b")
            change()

    def rated(self, risk):
        return lambda: setattr(self, "risk", risk)

    def rewritten(self):
        for name in ("build.md", "release.md"):
            self.write(self.saved(), name, f"## Release steps\n\n{settles.STEPS}\n")

    def reopened(self):
        run = self.opened("high")
        self.risk = "low"
        self.engine._wait(run, run.reason, "gate")
        self.engine.save(run)

    def lowered_before_any_try(self):
        self.opened("high")
        self.risk = "low"

    def test_each_no_keeps_the_gate_from_the_principal_on_every_path(self):
        rows = {
            "a high label lowered": (lambda: self.changed(lambda: self.opened("high"), self.rated("low")), "its risk is high"),
            "a high label lowered before any try": (self.lowered_before_any_try, "its risk is high"),
            "a high label lowered and the gate opened again": (self.reopened, "its risk is high"),
            "a label added": (lambda: self.changed(lambda: self.opened(""), self.rated("low")), "no risk label"),
            "a rise to medium taken back": (lambda: self.changed(self.risen, self.rated("low")), "its risk has risen to medium"),
            "a rise to high taken back": (lambda: (self.opened(), self.rated("high")(), self.changed(lambda: None, self.rated("low"))), "its risk is high"),
            "a label taken off and put back": (lambda: (self.opened(), self.rated("")(), self.changed(lambda: None, self.rated("low"))), "no risk label"),
            "the words By you: cut": (lambda: self.changed(lambda: self.opened(steps="- By you: sign it."), self.rewritten), "By you:"),
            "the missing list written": (lambda: self.changed(self.unread, self.rewritten), "can't read its list"),
            "on hold": (self.held, "on hold: wait for ann"),
            "a no and a retry": (lambda: self.refused(self.opened()), "said no"),
            "a no and a retry at the checks": (lambda: self.refused(self.at_checks()), "said no"),
            "waits on data": (lambda: self.engine.wait_on_data(self.opened()), "waits on data"),
            "failed live check": (self.failed_live_check, "live check ended as FAILED"),
            "unstarted live check": (self.unstarted_live_check, "live check did not start"),
            "edited": (self.edited, "someone who doesn't steer changed"),
            "high risk": (lambda: self.opened("high"), "its risk is high"),
            "no risk": (lambda: self.opened(""), "no risk label"),
            "risen risk": (self.risen, "its risk has risen to medium"),
            "by you": (lambda: self.opened(steps="- By you: sign it."), "By you:"),
            "unread": (self.unread, "can't read its list"),
            "opened before": (self.before, "opened as a gate for the person"),
        }
        for name, (act, why) in rows.items():
            with self.subTest(name):
                self.setUp()
                act()
                run = self.saved()
                self.assertEqual((run.stands, run.for_principal, heading(run)), ("wait", False, "With people" if run.on_data else "Needs you"))
                self.assertEqual(bool(full_pile([run], [], 1)), not run.on_data)
                with mock.patch.object(owners, "principal_live", return_value=True):
                    said = " ".join(text for _, text in principal_wait.logged(self.engine, self.engine.store.history(), ""))
                self.assertNotIn("you can settle", said)
                with contextlib.redirect_stdout(io.StringIO()) as out:
                    status.show_status(self.engine, {"repos": {}})
                self.assertNotIn("waits for the Principal", out.getvalue())
                with self.assertRaisesRegex(ToolError, why):
                    self.prove("a", "b")
                after = self.saved()
                self.assertEqual((after.stands, after.current["id"], after.hold_reason), ("wait", run.current["id"], run.hold_reason))
                self.assertEqual(self.events("gate_proved"), [])

    def test_a_dropped_gate_is_settled_by_nobody(self):
        run = self.engine.drop(self.opened())
        self.assertFalse(run.for_principal)
        with self.assertRaisesRegex(ToolError, "isn't at release steps"):
            self.prove("a", "b")

    @mock.patch.object(owners, "principal_live", lambda store: True)
    def test_the_gate_is_back_with_the_principal_once_the_hold_ends(self):
        self.held()
        hold.hold(self.engine, ["hold", "off", "r/7"])
        self.assertTrue(self.saved().for_principal)
        [(_, said)] = principal_wait.logged(self.engine, self.events("hold_ended"), "")
        self.assertIn("r/7 waits at a gate you can settle", said)
        self.prove("a", "b")
        self.assertEqual(self.saved().how, "merged")

    def test_the_end_of_a_hold_at_a_gate_of_the_person_says_it_waits_for_the_person(self):
        self.opened("high")
        for argv in (["hold", "r/7", "wait"], ["hold", "off", "r/7"]):
            hold.hold(self.engine, argv)
        [(_, said)] = principal_wait.logged(self.engine, self.events("hold_ended"), "")
        self.assertIn("r/7 waits for the person", said)


class Dropped(unittest.TestCase):
    URL = Table.URL
    delivered, merged, setUp, write, at_release, saved = Table.delivered, Table.merged, Table.setUp, Table.write, Table.at_release, Table.saved

    def assert_over(self):
        steps = len(self.saved().pipeline["steps"])
        self.engine.land(self.saved())  # once, as a second landing would end a run that a first one set going
        run = self.saved()
        self.assertEqual((run.stands, run.how, run.label, len(run.pipeline["steps"])), ("finished", "merged", "in prod", steps))

    def test_a_drop_at_the_gate_starts_none_of_its_measure_steps(self):
        run = self.at_release(f"- Refresh the data.\n{MEASURE}")
        self.assertEqual(run.current["id"], "release")
        self.engine.drop(run, "Not worth it.")
        self.assert_over()

    def dropped_in_preprod(self, steps):
        self.setUp()
        self.merged("dev", f"## After merge\n\n- x\n\n## Release steps\n\n{steps}")
        run = self.engine.land(self.delivered())
        self.assertEqual(run.current["id"], "after-merge")
        run.stands = "stop"
        self.engine.drop(run)
        self.tools.reaches = True
        self.engine.clock = lambda: 1000.0 + 2 * PROD_CHECK

    def test_a_drop_in_preprod_starts_no_wait_for_data_in_prod(self):
        self.dropped_in_preprod(MEASURE)
        self.assert_over()

    def test_a_drop_in_preprod_still_opens_the_gate_in_prod_for_its_steps_by_hand_alone(self):
        for steps in ("- Refresh the data.", f"- Refresh the data.\n{MEASURE}"):
            with self.subTest(steps):
                self.dropped_in_preprod(steps)
                self.engine.land(self.saved())
                run = self.saved()
                self.assertEqual((run.stands, run.current["id"], "measures" in run.current), ("wait", "release", False))
                listed = (self.engine.store.files(run) / "release.md").read_text(encoding="utf-8")
                self.assertIn("Refresh the data.", listed)
                self.assertNotIn("Measure:", listed)
                self.engine.approve(run)
                self.assertEqual((self.saved().how, self.saved().label), ("merged", "in prod"))


if __name__ == "__main__":
    unittest.main()
