"""A stopped live check that is passed by hand or dropped leaves its `release` gate with the person: features/release_steps.md."""

import isolation  # noqa: F401
import collections
import random
import unittest
from unittest import mock

import test_live_check as live_tests
from workshop import acting
from workshop.boardview import heading
from workshop.features import release_steps
from workshop.shell import ToolError
from workshop.sources import WorkItem
from workshop.tick import advance_all, check_work_items

LINE = live_tests.LINE
BY_HAND = "- Refresh the data"
BODY = f"{LINE}\n{BY_HAND}"
RISKS = ("low", "medium", "high", "")
NOT_PASSED = "its live check did not pass"
STEPS = (BY_HAND, "- Rotate the key", "- By you: sign the form", "- Measure: errors. Aim: none. Ready: in a week.", "- [ ] Purge the cache", "- Before the merge: tell the team")


class Stopped(unittest.TestCase):
    URL = live_tests.Release.URL
    land, events, inside, one = live_tests.Release.land, live_tests.Release.events, live_tests.Release.inside, live_tests.Release.one

    def setUp(self):
        live_tests.Release.setUp(self)
        self.risk = "low"
        self.engine.risk_for = lambda run: self.risk
        patch = mock.patch.object(acting, "sessions", lambda: [("s1", str(self.engine.store.root / "principal"))])
        patch.start()
        self.addCleanup(patch.stop)

    def saved(self):
        return self.engine.store.load("r", "7")

    def merged_run(self, body=BODY):
        run = self.land(body)
        (self.engine.store.files(run) / "build.md").write_text(f"## Release steps\n\n{body}\n", encoding="utf-8")
        return run

    def ended(self, how, body=BODY, run=None):
        """Stops the run at its live check, then passes it by hand (`accept`) or drops it (`drop`)."""
        run = run or self.merged_run(body)
        self.engine._stop_run(run, "The agent ended with no verdict.", "broken")
        self.engine.save(run)
        getattr(self.engine, how)(self.saved())
        return self.saved()

    def tick(self):
        check_work_items(self.engine)
        return self.saved()

    def release_md(self):
        return (self.engine.store.files(self.saved()) / "release.md").read_text(encoding="utf-8")

    def assert_the_person_keeps_the_gate(self, run):
        self.assertEqual((run.stands, run.current["id"], run.how), ("wait", "release", ""))
        self.assertEqual((run.gate_no, run.for_principal, heading(run)), (NOT_PASSED, False, "Needs you"))

    def test_an_override_opens_the_gate_at_the_next_tick_and_does_not_end_the_run(self):
        for risk in ("low", "high"):
            with self.subTest(risk):
                self.setUp()
                self.risk = risk
                run = self.ended("accept")
                self.assertEqual((run.stands, run.how, run.over), ("finished", "", False))
                self.assert_the_person_keeps_the_gate(self.tick())

    def test_the_gate_says_the_check_did_not_pass_and_prove_refuses_for_that(self):
        for how in ("drop", "accept"):
            with self.subTest(how):
                self.setUp()
                self.ended(how)
                run = self.tick()
                self.assertIn("its live check didn't pass", run.reason)
                with self.assertRaisesRegex(ToolError, NOT_PASSED):
                    release_steps.prove(self.engine, ["prove", "r/7", "a", "b"])

    def test_the_gate_waits_for_the_person_at_any_risk(self):
        for how in ("drop", "accept"):
            for risk in RISKS:
                with self.subTest(how=how, risk=risk):
                    self.setUp()
                    self.risk = risk
                    self.ended(how)
                    self.assert_the_person_keeps_the_gate(self.tick())

    def test_release_md_lists_the_line_of_the_check_with_the_other_steps(self):
        for how in ("drop", "accept"):
            with self.subTest(how):
                self.setUp()
                self.ended(how)
                self.tick()
                for line in (LINE, BY_HAND):
                    self.assertIn(line, self.release_md())

    def test_after_a_pass_the_principal_can_still_settle_the_other_steps(self):
        run = self.merged_run()
        self.inside(run)
        advance_all(self.engine)
        run = self.saved()
        self.assertEqual((run.stands, run.current["id"], run.for_principal), ("wait", "release", True))
        self.assertEqual(run.reason, "The live check passed, and it has release steps to do by hand.")
        self.assertNotIn(LINE, self.release_md())

    def test_a_work_item_that_cant_be_read_keeps_the_run_open_for_a_later_tick(self):
        for how in ("drop", "accept"):
            with self.subTest(how):
                self.setUp()
                self.ended(how)
                with mock.patch.object(self.source, "get", side_effect=ToolError("no answer")):
                    run = self.tick()
                self.assertEqual((run.stands, run.over), ("finished", False))
                self.assert_the_person_keeps_the_gate(self.tick())

    def test_an_edit_after_the_yes_stays_the_reason_of_the_gate(self):
        for how in ("drop", "accept"):
            with self.subTest(how):
                self.setUp()
                self.ended(how)
                self.source.guard = lambda key, below="": "eve changed it."
                run = self.tick()
                self.assertEqual((run.current["id"], run.gate_no, run.for_principal), ("release", "someone who doesn't steer changed its work item", False))

    def test_an_edit_that_takes_every_step_out_keeps_the_gate_with_the_person(self):
        for how in ("drop", "accept"):
            with self.subTest(how):
                self.setUp()
                self.ended(how)
                self.source.guard = lambda key, below="": "eve changed it."
                self.source.get = lambda key: WorkItem(key, "Title", "Body", description="Body")
                self.tools.pr = self.tools.pr | {"body": ""}
                run = self.tick()
                self.assertEqual((run.stands, run.current["id"], run.gate_no, run.for_principal), ("wait", "release", "someone who doesn't steer changed its work item", False))

    def test_with_no_release_steps_left_the_run_ends_as_merged(self):
        for how in ("drop", "accept"):
            with self.subTest(how):
                self.setUp()
                self.ended(how)
                self.source.get = lambda key: WorkItem(key, "Title", "Body", description="Body")
                self.tools.pr = self.tools.pr | {"body": ""}
                run = self.tick()
                self.assertNotIn("release", [s["id"] for s in run.pipeline["steps"]])
                self.assertEqual((run.how, self.source.moves[-1]), ("merged", "merged"))

    def test_a_pass_the_agent_wrote_before_the_stop_changes_nothing(self):
        for how in ("drop", "accept"):
            with self.subTest(how):
                self.setUp()
                run = self.merged_run()
                (self.engine.store.files(run) / "live-check.md").write_text("VERDICT: PASS\n", encoding="utf-8")
                self.ended(how, run=run)
                self.assert_the_person_keeps_the_gate(self.tick())
                self.assertIn(LINE, self.release_md())

    def generated(self, seed):
        chance = random.Random(seed)
        self.setUp()
        self.risk = chance.choice(RISKS)
        return chance, "\n".join([LINE, *chance.sample(STEPS, chance.randint(0, 3))])

    def test_no_gate_of_a_check_that_did_not_pass_is_ever_the_principals(self):
        for seed in range(48):
            chance, body = self.generated(seed)
            end = chance.choice(("accept", "drop", "failed", "over budget"))
            with self.subTest(seed=seed, end=end, risk=self.risk, body=body):
                if end in ("accept", "drop"):
                    self.ended(end, body)
                    self.tick()
                else:
                    store = self.inside(self.merged_run(body))
                    store.save(self.one("2", stands="stop" if end == "failed" else "working", reason="CI red"))
                    if end == "over budget":
                        store.note("scratch", "2", "spent", step="build", turns=1, model="m", tokens_in=1, tokens_out=1, minutes=1, usd=2.5)
                    advance_all(self.engine)
                run = self.saved()
                self.assertEqual((run.stands, run.current["id"], run.for_principal), ("wait", "release", False))

    def test_more_ticks_open_one_gate_and_start_no_second_check(self):
        for seed in range(32):
            chance, body = self.generated(seed)
            how = chance.choice(("accept", "drop"))
            unread = [chance.random() < 0.4 for _ in range(chance.randint(0, 3))]
            with self.subTest(seed=seed, how=how, risk=self.risk, unread=unread, body=body):
                self.ended(how, body)
                for fails in unread:
                    if fails:
                        with mock.patch.object(self.source, "get", side_effect=ToolError("no answer")):
                            self.tick()
                    else:
                        self.tick()
                self.tick()
                once = (self.release_md(), self.saved().pipeline["steps"])
                for _ in range(chance.randint(1, 3)):
                    self.tick()
                run = self.saved()
                self.assertEqual((self.release_md(), run.pipeline["steps"]), once)
                self.assertEqual([s["id"] for s in run.pipeline["steps"]].count("release"), 1)
                self.assertEqual(len(self.events("live_check")), 1)
                steps = collections.Counter(line for line in self.release_md().splitlines() if line.startswith("- "))
                self.assertEqual(max(steps.values()), 1)


if __name__ == "__main__":
    unittest.main()
