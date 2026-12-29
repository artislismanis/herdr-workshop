import isolation  # noqa: F401
import random
import unittest

import test_engine_finding_tests
import test_engine_proof
import test_engine_steps
import test_hidden_check_passed_before
from workshop import operator, rules
from workshop.engine_base import CHANGED
from workshop.shell import ToolError

WAIT = 10 * 60
PREFLIGHT = {"qa": "make test", "preflight": "login"}


def lose_track(*args):
    raise ToolError("a file went away")


class Dies:
    """What each harness needs to kill the command now running and let the rule's wait pass."""

    def die(self, run):
        self.tools.dead = {run.command_pid}
        run = self.engine.advance(run)
        self.tools.dead = set()
        return run

    def wait(self, run):
        self.now += WAIT - 1
        run = self.engine.advance(run)
        self.assertEqual(run.phase, "")
        self.now += 1
        return self.engine.advance(run)

    def waits(self, run):
        """The stop went to the rule, which matches the text the code raised."""
        self.assertEqual((run.stands, run.phase, run.wake_at, run.reason), ("working", "", self.now + WAIT, ""))
        reason = run.restarted[2]
        self.assertEqual((rules.match(reason, "broken", run.restarted[3]), rules.match(reason, "broken")), (rules.DIED, rules.DIED))

    def stops(self, run):
        self.assertEqual((run.stands, run.ruled), ("stop", {}))
        self.assertIsNone(rules.match(run.reason, run.reason_code, run.reason_word))
        self.assertIsNone(rules.match(run.reason, "broken"))  # nor by its text alone


class EarlyChecks(Dies, test_engine_steps.Commands):
    # The harness alone: its own tests run from its own file.
    for name in [n for n in vars(test_engine_steps.Commands) if n.startswith("test_")]:
        locals()[name] = None

    def test_dead_early_checks_wait_and_go_first_again_and_a_second_death_stops(self):
        run = self.die(self.at_qa(PREFLIGHT))
        self.waits(run)
        run = self.wait(run)
        self.assertEqual((run.preflighting, self.tools.commands), (True, ["login", "login"]))
        run = self.die(run)
        self.assertEqual(run.stands, "stop")
        self.assertTrue(run.reason.startswith("preflight process died without an exit code, so qa never ran. See "), run.reason)
        self.assertEqual(operator.stopped(run), run.reason)

    def test_one_retry_covers_the_early_checks_and_qa(self):
        run = self.wait(self.die(self.at_qa(PREFLIGHT)))
        run = self.die(self.preflighted(run, 0))
        self.assertEqual(run.stands, "stop")
        self.assertTrue(run.reason.startswith("qa process died without an exit code. See "), run.reason)

    def test_dead_early_checks_that_changed_files_stop_at_once(self):
        run = self.at_qa(PREFLIGHT)
        self.tools.touched_files = ["uv.lock"]
        run = self.die(run)
        self.stops(run)
        self.assertIn(f"and {CHANGED}, so qa never ran", run.reason)
        self.assertIn("- uv.lock", (self.engine.store.files(run) / "qa.md").read_text(encoding="utf-8"))
        self.assertEqual(operator.stopped(run), "")

    def test_dead_early_checks_whose_files_cant_be_checked_stop_at_once(self):
        run = self.at_qa(PREFLIGHT)
        self.tools.touched = lose_track
        run = self.die(run)
        self.stops(run)
        self.assertIn("couldn't check whether it changed files", run.reason)
        self.assertEqual(operator.stopped(run), "")


class DeadProof(Dies, test_engine_proof.Proving):
    def test_a_dead_base_or_head_run_waits_and_starts_the_proof_again(self):
        for side in ("base", "head"):
            with self.subTest(side):
                self.setUp()
                run = self.to_proof()
                if side == "head":
                    run = self.ran(run, "base", 1)
                run = self.die(run)
                self.waits(run)
                run = self.wait(run)
                self.assertEqual(run.phase, "proof-base")
                run = self.die(run)
                self.assertEqual((run.stands, run.current["id"]), ("stop", "proof"))
                self.assertEqual(run.reason, "The proof's base run ended without a readable exit code, as after a restart of the machine, so it says nothing about the test. Retry to run it again.")

    def test_a_dead_run_that_lost_an_edit_stops_at_once(self):
        run = self.to_proof()
        self.tools.edited_under = [("a.py", "abc123")]
        run = self.die(run)
        self.stops(run)
        self.assertIn("a.py (blob abc123)", run.reason)

    def test_a_dead_run_that_changed_files_stops_at_once(self):
        run = self.to_proof()
        self.tools.proof_trees, self.tools.touched_files = ["other-tree"], ["new.log"]
        run = self.die(run)
        self.stops(run)
        self.assertIn(f"The proof's base run {CHANGED}: new.log.", run.reason)
        self.assertEqual(operator.stopped(run), "")

    def test_a_dead_run_whose_files_cant_be_checked_stops_at_once(self):
        run = self.to_proof()
        self.tools.proof_snapshot = lose_track
        run = self.die(run)
        self.stops(run)
        self.assertIn("couldn't check whether it changed files", run.reason)
        self.assertEqual((operator.stopped(run), run.proof_laid), ("", False))


class DeadHidden(Dies, test_hidden_check_passed_before.Reviewed):
    def test_a_dead_hidden_run_waits_and_starts_the_proof_again(self):
        run = self.die(self.to_proof())
        self.waits(run)
        run = self.wait(run)
        self.assertEqual(run.phase, "proof-hidden-0")
        run = self.die(run)
        self.assertEqual((run.stands, run.current["id"]), ("stop", "proof"))
        self.assertTrue(run.reason.startswith("The proof's hidden-0 run ended without a readable exit code"), run.reason)

    def test_a_dead_hidden_run_after_a_failed_line_still_waits(self):
        run = self.ran(self.to_proof(), "hidden-0", 1)
        self.waits(self.die(run))

    def test_a_dead_hidden_run_that_changed_files_stops_at_once(self):
        run = self.to_proof()
        self.tools.proof_trees, self.tools.touched_files = ["other-tree"], ["new.log"]
        run = self.die(run)
        self.stops(run)
        self.assertIn(f"The proof's hidden-0 run {CHANGED}: new.log.", run.reason)


class DeadFindingTest(Dies, test_engine_finding_tests.FindingTests):
    for name in [n for n in vars(test_engine_finding_tests.FindingTests) if n.startswith("test_")]:
        locals()[name] = None

    def test_a_dead_test_run_of_a_finding_stops_as_before(self):
        run = self.die(self.rework_and_land(self.review()))
        self.stops(run)
        self.assertIn("The proof's red-F1 run ended without a readable exit code", run.reason)
        self.assertEqual(run.reason_word, "proof-lost")


class NeverAfterAChange(Dies, test_engine_proof.Proving):
    def test_no_dead_run_is_retried_after_changed_files_or_a_lost_edit(self):
        """A rule that always holds, over cases built from a fixed seed."""
        pick = random.Random(1625)
        for turn in range(60):
            command = pick.choice(["preflight", "qa", "base", "head", "hidden"])
            changed, unchecked = pick.random() < 0.3, pick.random() < 0.2
            lost = command == "base" and pick.random() < 0.3  # only a base run lays other files
            with self.subTest(turn=turn, command=command, changed=changed, unchecked=unchecked, lost=lost):
                harness = {"preflight": EarlyChecks, "qa": EarlyChecks, "hidden": DeadHidden}.get(command, DeadProof)()
                harness.setUp()
                if command in ("preflight", "qa"):
                    run = harness.at_qa(PREFLIGHT if command == "preflight" else {"qa": "x"})
                else:
                    run = harness.to_proof()
                    if command == "head":
                        run = harness.ran(run, "base", 1)
                if changed:
                    harness.tools.touched_files = ["uv.lock"]
                    harness.tools.proof_trees = ["other-tree"]
                if unchecked:
                    harness.tools.touched = harness.tools.proof_snapshot = lose_track
                    harness.tools.snapshot = lose_track
                if lost:
                    harness.tools.edited_under = [("a.py", "")]
                run = harness.die(run)
                self.assertEqual(run.stands, "stop" if changed or unchecked or lost else "working")


if __name__ == "__main__":
    unittest.main()
