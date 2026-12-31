import isolation  # noqa: F401
import json
import os
import random
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from workshop import hidden  # noqa: E402
from workshop.board import Board  # noqa: E402
from workshop.features.hidden_check import NO_REASON  # noqa: E402
from workshop.pipeline import expand, validate  # noqa: E402
from fakes import Case  # noqa: E402
from workshop.shell import ToolError  # noqa: E402
from workshop.sources import WorkItem  # noqa: E402
from test_engine_proof import REVIEW, TEST, built, left_as_it_is  # noqa: E402

TASKS = "# Plan\n\n## Done when\n\n- A locked account is refused.\n- It stays locked.\n- The message reads well.\n\nBug: no\nVERDICT: READY\n"
CODE = "    assert login('sam', 'wrong').refused_for_good"
ENTRIES = [
    {"line": 1, "files": ["tests/test_lock.py"], "test": "tests/test_lock.py::test_locks"},
    {"line": 2, "files": ["tests/test_stays.py"], "test": "tests/test_stays.py::test_stays"},
    {"line": 3, "reason": "Only a person can judge wording."},
]
STEPS = ["tasks", "acceptance-tests", "build", "proof", "ai-review"]


class Hidden(Case):
    def to_build(self, steps=STEPS, commands={"test": 'pytest "$TEST"'}, entries=ENTRIES, bug="no", **kwargs):
        pipeline = validate(expand({"steps": [s for s in steps]}, "x"))
        run = self.engine.start("repo", "DE-1", self.root, "main", pipeline, self.source, commands=commands, **kwargs)
        run = self.finish_agent(run, run.step_agent or run.agent, "tasks", TASKS.replace("Bug: no", f"Bug: {bug}"))
        if "acceptance-tests" in steps:
            self.write_tests(entries)
            run = self.finish_agent(run, run.step_agent, "acceptance-tests", "VERDICT: READY\n")
        return run

    def write_tests(self, entries):
        folder = self.kept() / "hidden-tests"
        (folder / "tree" / "tests").mkdir(parents=True, exist_ok=True)
        for name in ("test_lock.py", "test_stays.py"):
            (folder / "tree" / "tests" / name).write_text(f"def test_it():\n{CODE}\n", encoding="utf-8")
        (folder / "manifest.json").write_text(json.dumps({"lines": entries}), encoding="utf-8")

    def build(self, run, report=None):
        return self.finish_agent(run, run.step_agent or run.agent, "build", built() if report is None else report)

    def to_proof(self, **kwargs):
        return self.build(self.to_build(**kwargs))

    def listed(self):
        """The `TEST` of each hidden test that the last command was given to run."""
        return [one["test"] for one in json.loads(hidden.command_file(self.kept(), "proof-hidden", "json").read_text(encoding="utf-8"))["tests"]]

    def changed(self):
        """Looks at the files as the runner of the hidden tests does, and takes no tree from what the next look gets."""
        trees = list(self.tools.proof_trees)
        try:
            return self.tools.proof_snapshot(self.tools.work) != self.engine.store.load("repo", "DE-1").proof_tree
        except ToolError:
            return False
        finally:
            self.tools.proof_trees = trees

    def stand_in(self, side, code, output="ran"):
        """What a test run leaves. For a hidden test it stands in for their runner, which ends after the last one, or after one that changed files."""
        log, finished = hidden.command_file(self.kept(), f"proof-{side}", "log"), self.records() / f"proof-{side}.exit"
        log.write_text(f"{output}\n", encoding="utf-8")
        finished.write_text(f"{code}\n", encoding="utf-8")
        if side.startswith("hidden-") and code != "":
            changed = self.changed()
            if changed or int(side.removeprefix("hidden-")) + 1 == len(self.listed()):
                (self.records() / "proof-hidden.exit").write_text("3\n" if changed else "0\n", encoding="utf-8")

    def ran(self, run, side, code, output="ran"):
        self.stand_in(side, code, output)
        return self.engine.advance(run)

    def both(self, run, first=0, second=0):
        return self.ran(self.ran(run, "hidden-0", first), "hidden-1", second)

    def copy(self, name="test_lock.py"):
        return self.tools.work / "tests" / name

    def file(self, name):
        return self.engine.store.file(self.engine.store.load("repo", "DE-1"), name).read_text(encoding="utf-8")


class Proved(Hidden):
    writes_notes = True

    def test_a_missed_done_line_fails_the_build_that_passes_without_the_step(self):
        run = self.build(self.to_build([s for s in STEPS if s != "acceptance-tests"]))
        self.assertEqual((run.current["id"], self.tools.commands), ("ai-review", []))
        self.assertIn("VERDICT: PASS", self.file("proof.md"))
        self.setUp()
        run = self.to_proof()
        run = self.ran(run, "hidden-0", 1, f">{CODE}\nE   AssertionError")
        run = self.ran(run, "hidden-1", "timeout")
        self.assertEqual((run.current["id"], run.stands), ("build", "working"))
        self.assertIn("The proof of the change didn't stand", self.tools.prompts[-1][1])
        proof = self.file("proof.md")
        self.assertIn("Done line 1, 'A locked account is refused.': its hidden test fails, with exit code 1.", proof)
        self.assertIn("Done line 2, 'It stays locked.': its hidden test ran past its time limit.", proof)
        self.assertIn("VERDICT: FAILED", proof)
        self.assertNotIn(CODE.strip(), proof)
        self.assertEqual(list(self.kept().glob("proof-*.log")), [])  # where the builder could read them

    def proofs(self):
        return [e["hidden_failed"] for e in self.engine.store.history() if e["type"] == "proof"]

    def test_the_proof_event_counts_the_hidden_tests_that_failed(self):
        self.ran(self.ran(self.to_proof(), "hidden-0", 1), "hidden-1", "timeout")
        self.assertEqual(self.proofs(), [2])

    def test_the_proof_event_counts_none_where_they_pass(self):
        self.both(self.to_proof())
        self.assertEqual(self.proofs(), [0])

    def test_green_hidden_tests_move_on_and_leave_the_worktree_as_it_was(self):
        run = self.to_proof()
        self.assertEqual((run.phase, self.listed()), ("proof-hidden", ["tests/test_lock.py::test_locks", "tests/test_stays.py::test_stays"]))
        run = self.ran(run, "hidden-0", 0)
        run = self.ran(run, "hidden-1", 0)
        self.assertEqual((run.current["id"], len(self.tools.commands)), ("ai-review", 1))
        self.assertEqual(([self.copy().exists(), self.copy("test_stays.py").exists()], run.hidden_laid), ([False, False], []))
        for report in ("proof.md", "evidence.md"):
            self.assertIn("Done line 3, 'The message reads well.': Only a person can judge wording.", self.file(report))

    def test_the_board_shows_a_running_hidden_tests_output(self):
        run = self.to_proof()
        hidden.command_file(self.kept(), "proof-hidden-0", "log").write_text("collected 1 item\n", encoding="utf-8")
        lines = Board.alive(SimpleNamespace(store=self.engine.store), run, 100)
        self.assertIn("collected 1 item", " ".join(line.text for line in lines))

    def test_a_red_proof_takes_its_copies_out_and_the_next_lays_them_again(self):
        run = self.both(self.to_proof(), 1)
        self.assertEqual((self.copy().exists(), run.hidden_laid), (False, []))
        run = self.build(run)
        self.assertEqual(run.phase, "proof-hidden")
        self.assertIn(CODE, self.copy().read_text(encoding="utf-8"))

    def test_a_committed_file_that_differs_is_never_written_over_and_proof_stops(self):
        run = self.to_build()
        fixed = "def test_it():\n    pass  # the agent's fix\n"
        self.copy().parent.mkdir(parents=True)
        self.copy().write_text(fixed, encoding="utf-8")
        self.tools.held = {"tests/test_lock.py": fixed}
        run = self.build(run)
        self.assertEqual((run.stands, run.current["id"], self.tools.commands, run.hidden_laid), ("stop", "proof", [], []))
        self.assertIn("committed files differ from them: tests/test_lock.py.", self.file("hidden-tests/stop-reason.md"))
        self.assertNotIn(CODE.strip(), run.reason)
        self.assertEqual(self.copy().read_text(encoding="utf-8"), fixed)
        self.assertFalse(self.copy("test_stays.py").exists())
        self.assertEqual(self.engine.accept(run).current["id"], "ai-review")
        self.assertEqual(self.copy().read_text(encoding="utf-8"), fixed)

    def test_a_copy_the_agent_edited_since_proof_laid_it_is_left_and_proof_stops(self):
        run = self.to_proof()
        edited = "def test_it():\n    pass  # the agent's fix\n"
        self.copy().write_text(edited, encoding="utf-8")
        run.phase = ""
        self.engine.save(run)
        run = self.engine.advance(run)
        self.assertEqual((run.stands, run.current["id"], run.hidden_laid), ("stop", "proof", []))
        self.assertIn("edited since proof laid its copies: tests/test_lock.py.", self.file("hidden-tests/stop-reason.md"))
        self.assertNotIn(CODE.strip(), run.reason)
        self.assertEqual(self.copy().read_text(encoding="utf-8"), edited)
        self.assertFalse(self.copy("test_stays.py").exists())

    def test_a_committed_file_that_matches_the_hidden_copy_is_run_and_stays_as_committed(self):
        run = self.to_build()
        same = f"def test_it():\n{CODE}\n"
        self.copy().parent.mkdir(parents=True)
        self.copy().write_text(same, encoding="utf-8")
        self.tools.held = {"tests/test_lock.py": same}
        run = self.build(run)
        self.assertEqual((run.stands, run.phase), ("working", "proof-hidden"))
        run = self.both(run)
        self.assertEqual(run.current["id"], "ai-review")
        self.assertEqual(self.copy().read_text(encoding="utf-8"), same)
        self.assertFalse(self.copy("test_stays.py").exists())

    def test_a_proof_that_stops_after_laying_takes_its_copies_out(self):
        run = self.to_proof()
        self.tools.dead.add(run.command_pid)
        run = self.ran(run, "hidden-0", "")
        self.assertEqual((run.stands, run.wake_at), ("working", self.now + 10 * 60))
        self.assertEqual((self.copy().exists(), run.hidden_laid), (False, []))
        self.tools.dead.clear()
        self.now += 10 * 60
        run = self.engine.advance(run)
        self.assertEqual((run.phase, self.copy().exists()), ("proof-hidden", True))
        self.tools.dead.add(run.command_pid)
        run = self.ran(run, "hidden-0", "")
        self.assertEqual(run.stands, "stop")
        self.assertEqual((self.copy().exists(), run.hidden_laid), (False, []))

    def test_a_restart_of_the_run_still_knows_its_own_copies(self):
        self.both(self.to_proof(), 1)
        run = self.build(self.to_build(restart=True))
        self.assertEqual((run.stands, run.phase), ("working", "proof-hidden"))

    def test_a_file_proof_didnt_put_there_is_never_written_over(self):
        run = self.to_build()
        self.copy("test_stays.py").parent.mkdir(parents=True)
        self.copy("test_stays.py").write_text("the builder's", encoding="utf-8")
        run = self.build(run)
        self.assertEqual((run.stands, run.current["id"], self.tools.commands), ("stop", "proof", []))
        self.assertIn("tests/test_stays.py. Nothing was overwritten.", self.file("hidden-tests/stop-reason.md"))
        self.assertEqual(self.copy("test_stays.py").read_text(encoding="utf-8"), "the builder's")
        self.assertFalse(self.copy().exists())
        self.copy("test_stays.py").unlink()
        self.assertEqual(self.engine.retry(run).phase, "proof-hidden")

    def test_a_file_where_a_folder_goes_stops(self):
        run = self.to_build()
        (self.tools.work / "tests").write_text("a file", encoding="utf-8")
        run = self.build(run)
        self.assertEqual(run.stands, "stop")
        self.assertIn("put there: tests.", run.reason)

    def test_the_tests_are_pinned_and_a_reload_carries_on(self):
        run = self.to_proof()
        self.write_tests([ENTRIES[0], ENTRIES[1] | {"test": "swapped"}, ENTRIES[2]])
        run = self.ran(self.engine.store.load("repo", "DE-1"), "hidden-0", 1)
        self.assertEqual(self.listed(), ["tests/test_lock.py::test_locks", "tests/test_stays.py::test_stays"])
        self.ran(self.engine.store.load("repo", "DE-1"), "hidden-1", 0)
        self.assertIn("Done line 1", self.file("proof.md"))
        self.assertEqual(len(self.tools.commands), 1)

    def test_a_held_proof_passed_by_hand_leaves_no_copies(self):
        run = self.both(self.to_proof(), 1)
        for _ in range(2):
            run = self.both(self.build(run), 1)
        self.assertEqual((run.stands, run.current["id"]), ("stop", "proof"))
        self.assertEqual(self.engine.accept(run).current["id"], "ai-review")
        self.assertFalse(self.copy().exists())

    def test_a_proof_passed_before_they_ran_says_so(self):
        run = self.to_build()
        for _ in range(3):
            run = left_as_it_is(self, self.build(run, "Done."))
        self.assertEqual((run.stands, run.current["id"]), ("stop", "proof"))
        run = self.engine.accept(run)
        self.finish_agent(run, run.step_agent, "ai-review", REVIEW)
        self.assertIn("didn't run, as the proof stopped before them.", self.file("ai-review.md"))

    def test_a_bug_runs_base_head_then_the_hidden_tests(self):
        run = self.build(self.to_build(bug="yes"), built(regression=TEST))
        self.assertEqual(run.phase, "proof-base")
        run = self.ran(run, "base", 1)
        run = self.ran(run, "head", 0)
        self.assertEqual((run.phase, run.stands), ("proof-hidden", "working"))
        run = self.both(run)
        self.assertEqual((run.current["id"], len(self.tools.commands)), ("ai-review", 3))
        self.assertIn("red at the base, green with the change.", self.file("proof.md"))

    def test_a_bugs_report_carries_its_own_result_and_the_hidden_one(self):
        run = self.build(self.to_build(bug="yes"), built(regression=TEST))
        self.both(self.ran(self.ran(run, "base", 0), "head", 0), 0, 2)
        proof = self.file("proof.md")
        self.assertIn("The test passes at the base", proof)
        self.assertIn("Done line 2, 'It stays locked.': its hidden test fails, with exit code 2.", proof)

    def assert_unverified(self, run, why):
        self.assertEqual((run.current["id"], self.tools.commands), ("ai-review", []))
        run = self.finish_agent(run, run.step_agent, "ai-review", REVIEW)
        self.assertIn(f"- Unverified: the hidden acceptance tests didn't run, as {why}", self.file("ai-review.md"))

    def test_without_a_test_command_they_are_unverified_not_failed(self):
        self.assert_unverified(self.to_proof(commands={}), "the repo has no `test` command.")
        self.assertFalse(self.copy().exists())

    def test_without_a_usable_manifest_they_are_unverified_not_failed(self):
        run = self.to_build()
        (self.kept() / "hidden-tests" / "manifest.json").unlink()
        self.assert_unverified(self.build(run), "their manifest is missing or unusable.")


class PassedByHand(Hidden):
    writes_notes = True
    no_fresh_read = True

    def stopped_red(self, bug="no", note="The test is stale."):
        """Stopped at proof's cap with line 1's test red, then passed."""
        run = self.round(self.to_build(bug=bug))
        for _ in range(2):
            run = self.round(run)
        self.assertEqual((run.stands, run.current["id"]), ("stop", "proof"))
        return self.engine.accept(run, note)

    def round(self, run, first=1, second=0):
        run = self.build(run, built(regression=TEST) if run.bug else None)
        if run.bug:
            run = self.ran(self.ran(run, "base", 1), "head", 0)
        return self.both(run, first, second)

    def again(self, run):
        run.stands, run.reason = "stop", "The review stopped."
        self.engine.save(run)
        return self.engine.retry(run, to="build")

    def last_proof(self):
        return [e for e in self.engine.store.history() if e["type"] == "proof"][-1]

    def test_a_passed_line_that_fails_again_goes_on_and_is_recorded(self):
        for bug in ("no", "yes"):
            with self.subTest(bug=bug):
                self.setUp()
                run = self.round(self.again(self.stopped_red(bug)))
                self.assertEqual(run.current["id"], "ai-review")
                proof = self.file("proof.md")
                self.assertIn("## Failed on lines you passed by hand", proof)
                self.assertIn("Done line 1, 'A locked account is refused.': its hidden test fails, with exit code 1.", proof)
                self.assertIn("VERDICT: PASS", proof)
                self.assertNotIn(CODE.strip(), proof)
                self.assertEqual((self.last_proof()["hidden_failed"], self.last_proof()["passed_failed"]), (0, 1))
                self.finish_agent(run, run.step_agent, "ai-review", REVIEW)
                self.assertIn("You passed that line by hand", self.file("ai-review.md"))

    def test_a_line_not_passed_still_sends_the_run_back(self):
        run = self.round(self.again(self.stopped_red()), second=1)
        self.assertEqual(run.current["id"], "build")
        self.assertEqual((self.last_proof()["hidden_failed"], self.last_proof()["passed_failed"]), (1, 1))

    def test_a_new_done_line_that_fails_sends_the_run_back(self):
        run = self.stopped_red()
        (self.kept() / "tasks.md").write_text(TASKS.replace("- It stays", "- A new rule.\n- It stays"), encoding="utf-8")
        self.write_tests([ENTRIES[0], {**ENTRIES[1], "line": 2}, {"line": 3, "reason": "No test."}, {"line": 4, "reason": "No test."}])
        run = self.round(self.again(run), second=1)
        self.assertEqual(run.current["id"], "build")
        self.assertIn("Done line 2, 'A new rule.': its hidden test fails", self.file("proof.md"))

    def test_sending_the_tests_back_keeps_passed_lines_and_a_restart_drops_them(self):
        run = self.stopped_red()
        before = run.passed_lines
        run.stands, run.reason = "stop", "The review stopped."
        self.engine.save(run)
        run = self.engine.retry(run, to="acceptance-tests")
        self.assertEqual(run.passed_lines, before)
        run = self.engine.start("repo", "DE-1", self.root, "main", run.pipeline, self.source, commands=run.commands, restart=True)
        self.assertEqual(run.passed_lines, [])

    def test_a_rewritten_test_file_or_command_or_line_sends_the_run_back(self):
        tree = lambda: self.kept() / "hidden-tests" / "tree" / "tests" / "test_lock.py"
        rewrites = {
            "file": lambda: tree().write_text("def test_it():\n    assert False\n", encoding="utf-8"),
            "command": lambda: self.write_tests([{**ENTRIES[0], "test": "tests/test_lock.py"}, *ENTRIES[1:]]),
            "line": lambda: (self.kept() / "tasks.md").write_text(TASKS.replace("is refused", "is turned away"), encoding="utf-8"),
        }
        for what, rewrite in rewrites.items():
            with self.subTest(what):
                self.setUp()
                run = self.stopped_red()
                rewrite()
                self.assertEqual(self.round(self.again(run)).current["id"], "build")

    def test_a_renumbered_line_stays_passed(self):
        run = self.stopped_red()
        (self.kept() / "tasks.md").write_text(TASKS.replace("- A locked", "- New first.\n- A locked"), encoding="utf-8")
        self.write_tests([{**ENTRIES[0], "line": 2}, {**ENTRIES[1], "line": 3}, {"line": 1, "reason": "No test."}])
        self.assertEqual(self.round(self.again(run)).current["id"], "ai-review")

    def test_a_proof_that_stopped_partway_passes_what_had_failed(self):
        run = self.ran(self.to_proof(), "hidden-0", 1)
        self.tools.work.joinpath("made-by-the-test").write_text("x", encoding="utf-8")
        self.tools.proof_trees = ["changed"]
        run = self.ran(run, "hidden-1", 1)
        self.assertEqual(run.stands, "stop")
        self.assertIn("changed files, which would land in the PR", run.reason)
        self.assertIn("Done line 1, 'A locked account is refused.'", run.reason)
        self.assertNotIn("It stays locked.", run.reason)
        self.assertNotIn(ENTRIES[0]["test"], run.reason)
        self.assertEqual([line["line"] for line in self.engine.accept(run).passed_lines], ["A locked account is refused."])

    def test_a_stop_names_the_failed_lines_where_the_clean_up_fails_too(self):
        run = self.ran(self.to_proof(), "hidden-0", 1)
        self.tools.proof_trees = ["changed"]
        with patch.object(self.tools, "unlay", side_effect=ToolError("no room")):
            run = self.ran(run, "hidden-1", 1)
        self.assertIn("putting them back failed: no room", run.reason)
        self.assertIn("Done line 1, 'A locked account is refused.'", run.reason)

    def test_a_stop_on_a_tool_error_names_the_failed_lines(self):
        run = self.ran(self.to_proof(), "hidden-0", 1)
        with patch.object(self.tools, "proof_snapshot", side_effect=ToolError("git write-tree failed")):
            run = self.ran(run, "hidden-1", 0)
        self.assertEqual(run.stands, "stop")
        self.assertTrue(run.reason.startswith("proof failed: git write-tree failed"), run.reason)
        self.assertIn("Done line 1, 'A locked account is refused.'", run.reason)

    def test_a_stop_with_no_failed_line_to_waive_names_none(self):
        self.tools.proof_trees = ["head-tree", "changed"]
        run = self.ran(self.to_proof(), "hidden-0", 1)
        self.assertEqual(run.stands, "stop")
        self.assertNotIn("Done line", run.reason)

    def test_a_stop_leaves_out_a_line_passed_before(self):
        run = self.ran(self.build(self.again(self.stopped_red())), "hidden-0", 1)
        self.tools.proof_trees = ["changed"]
        run = self.ran(run, "hidden-1", 1)
        self.assertEqual(run.stands, "stop")
        self.assertNotIn("Done line", run.reason)

    def test_a_second_pass_on_a_line_replaces_the_first(self):
        run = self.stopped_red(note="The old note.")
        (self.kept() / "hidden-tests" / "tree" / "tests" / "test_lock.py").write_text("def test_it():\n    assert False\n", encoding="utf-8")
        run = self.again(run)
        for _ in range(3):
            run = self.round(run)
        run = self.engine.accept(run, "The new note.")
        self.assertEqual(self.engine.facts(run)["passed_lines"], [{"line": "A locked account is refused.", "note": "The new note."}])
        self.assertEqual(self.round(self.again(run)).current["id"], "ai-review")

    def test_two_lines_with_the_same_text_passed_at_once_both_stay_passed(self):
        run = self.to_build()
        (self.kept() / "tasks.md").write_text(TASKS.replace("It stays locked.", "A locked account is refused."), encoding="utf-8")
        for _ in range(3):
            run = self.round(run, second=1)
        run = self.engine.accept(run)
        self.assertEqual(len(run.passed_lines), 2)
        self.assertEqual(self.round(self.again(run), second=1).current["id"], "ai-review")

    def test_a_pass_ignores_an_earlier_rounds_failures(self):
        run = self.round(self.to_build())
        self.copy().parent.mkdir(exist_ok=True)
        self.copy().write_text("someone else's\n", encoding="utf-8")
        run = self.build(run)
        self.assertEqual((run.stands, run.current["id"]), ("stop", "proof"))
        self.assertEqual(self.engine.accept(run).passed_lines, [])

    def test_a_pass_at_another_step_passes_no_line(self):
        run = self.round(self.to_build())
        run.stands, run.reason = "stop", "The build stopped."
        self.assertEqual(self.engine.accept(run).passed_lines, [])

    def test_explain_lists_the_passed_lines_with_the_note(self):
        for note, said in (("The test is stale.", "The test is stale."), ("", "none")):
            with self.subTest(note):
                self.setUp()
                run = self.stopped_red(note=note)
                self.assertEqual(self.engine.facts(run)["passed_lines"], [{"line": "A locked account is refused.", "note": note}])
                self.assertIn(f"Passed by hand: A locked account is refused. Note: {said}", self.engine.explain(run))

    def test_explain_shows_a_note_of_several_lines_on_one(self):
        run = self.stopped_red(note="The test is stale.\n\nSee the thread.\r\nBye.")
        self.assertIn("Passed by hand: A locked account is refused. Note: The test is stale. See the thread. Bye.", self.engine.explain(run).splitlines())
        self.assertEqual(run.passed_lines[0]["note"], "The test is stale.\n\nSee the thread.\r\nBye.")

    def test_a_run_saved_before_passed_lines_loads_with_none(self):
        run = self.to_proof()
        path = self.engine.store.path(run.repo, run.key)
        saved = json.loads(path.read_text(encoding="utf-8"))
        del saved["passed_lines"], saved["hidden_red"]
        path.write_text(json.dumps(saved), encoding="utf-8")
        self.assertEqual(self.engine.store.load(run.repo, run.key).passed_lines, [])


class OneCommand(Hidden):
    """The engine's side of the one command that runs every hidden test."""

    def test_a_result_with_no_exit_code_is_never_a_pass(self):
        for said in ("", "passed"):
            with self.subTest(said=said):
                self.setUp()
                run = self.to_proof()
                self.stand_in("hidden-0", said)
                run = self.ran(run, "hidden-1", 0)
                self.assertEqual((run.stands, run.reason_word), ("stop", "proof-lost"))

    def test_one_command_is_given_every_test_and_no_look_starts_another(self):
        run = self.to_proof()
        self.assertEqual((run.phase, self.listed()), ("proof-hidden", [ENTRIES[0]["test"], ENTRIES[1]["test"]]))
        run = self.ran(run, "hidden-0", 0)
        self.assertEqual((run.current["id"], run.phase, len(self.tools.commands)), ("proof", "proof-hidden", 1))

    def test_a_run_that_an_earlier_workshop_left_at_one_test_ends_its_proof(self):
        run = self.to_proof()
        run.phase = "proof-hidden-1"
        self.engine.save(run)
        run = self.ran(run, "hidden-1", 1)
        self.assertEqual((run.stands, run.phase, self.listed()), ("working", "proof-hidden", [ENTRIES[0]["test"], ENTRIES[1]["test"]]))
        run = self.both(run, 1, 0)
        self.assertEqual(run.current["id"], "build")
        self.assertIn("Done line 1", self.file("proof.md"))
        self.assertNotIn("Done line 2, ", self.file("proof.md"))

    def test_a_code_from_an_earlier_proof_never_counts(self):
        self.to_proof()
        records = self.records()
        (records / "proof-hidden-1.exit").write_text("0\n", encoding="utf-8")
        run = self.engine.start("repo", "DE-1", self.root, "main", self.engine.store.load("repo", "DE-1").pipeline, self.source, commands={"test": 'pytest "$TEST"'}, restart=True)
        run = self.finish_agent(run, run.step_agent or run.agent, "tasks", TASKS)
        self.write_tests(ENTRIES)
        self.build(self.finish_agent(run, run.step_agent, "acceptance-tests", "VERDICT: READY\n"))
        self.assertEqual(list(records.glob("proof-hidden*.exit")), [])

    def test_a_second_death_still_lists_what_had_failed(self):
        run = self.to_proof()
        run.ruled["proof:process died"] = 1
        run = self.ran(run, "hidden-0", 1)
        self.tools.dead.add(run.command_pid)
        run = self.engine.advance(run)
        self.assertEqual(run.stands, "stop")
        self.assertIn("The proof's hidden-1 run ended without a readable exit code", run.reason)
        self.assertIn("Done line 1, 'A locked account is refused.'", run.reason)

    def test_the_look_stops_only_a_runner_that_hangs_past_the_limit_it_was_given(self):
        run = self.to_proof()
        limit = self.tools.limits[-1][0]
        hidden.command_file(self.kept(), "proof-hidden", "line").write_text(str(self.now), encoding="utf-8")
        self.engine.qa_minutes_for = lambda run: 1  # a change partway reaches the next proof
        self.now += limit
        run = self.engine.advance(run)
        self.assertEqual((run.phase, self.tools.stopped), ("proof-hidden", []))
        self.now += 1
        run = self.engine.advance(run)
        self.assertEqual((self.tools.stopped, run.stands, run.wake_at), ([4242], "working", self.now + 10 * 60))
        self.assertEqual(list(self.records().glob("proof-hidden*.exit")), [])

    def test_a_drop_of_the_copies_stops_the_command_first(self):
        run = self.to_proof()
        self.engine._take_out_hidden(run)
        self.assertEqual((self.tools.stopped, run.command_pid, self.copy().exists()), ([4242], 0, False))

    def test_the_board_shows_the_wait_and_then_the_output_of_the_newest_test(self):
        run = self.to_proof()
        alive = lambda: " ".join(line.text for line in Board.alive(SimpleNamespace(store=self.engine.store), run, 100))
        runner = hidden.command_file(self.kept(), "proof-hidden", "log")
        runner.write_text("Waiting for cores. No core is free for it yet.\n", encoding="utf-8")
        self.assertIn("Waiting for cores.", alive())
        os.utime(runner, (1, 1))
        hidden.command_file(self.kept(), "proof-hidden-0", "log").write_text("collected 1 item\n", encoding="utf-8")
        self.assertIn("collected 1 item", alive())

    def test_results_read_again_give_the_same_report_and_each_failed_line_once(self):
        """The same result when run twice, over results and ticks built from a fixed seed."""
        pick = random.Random(1792)
        for turn in range(20):
            codes = [pick.choice([0, 1, 137, "timeout"]) for _ in range(2)]
            looks, deaths = pick.randrange(3), pick.randrange(3)
            with self.subTest(turn=turn, codes=codes, looks=looks, deaths=deaths):
                self.setUp()
                run = self.to_proof()
                self.stand_in("hidden-0", codes[0])
                for _ in range(looks):
                    run = self.engine.advance(run)
                    self.assertEqual(len(run.hidden_red), codes[0] != 0)
                self.stand_in("hidden-1", codes[1])
                for _ in range(deaths):
                    with patch.object(self.engine, "_finish_proof", side_effect=KeyboardInterrupt), self.assertRaises(KeyboardInterrupt):
                        self.engine.advance(self.engine.store.load("repo", "DE-1"))
                run = self.engine.advance(self.engine.store.load("repo", "DE-1"))
                failed = [text for text, code in zip(("A locked account is refused.", "It stays locked."), codes) if code != 0]
                self.assertEqual(run.hidden_failed_before, failed)  # `hidden_red` as the proof ended
                self.assertEqual(self.file("proof.md").count(": its hidden test "), len(failed))

    def test_the_problems_and_verdict_match_those_of_one_test_at_a_time(self):
        """Old and new code agree, over exit codes built from a fixed seed."""

        def one_at_a_time(codes, texts):  # as the code before this wrote them, a test at a time
            problems = []
            for number, (text, code) in enumerate(zip(texts, codes), 1):
                if str(code) != "0":
                    ended = "ran past its time limit" if code == "timeout" else f"fails, with exit code {code}"
                    problems.append(f"Done line {number}, {text!r}: its hidden test {ended}.")
            return problems, "FAILED" if problems else "PASS"

        texts = ("A locked account is refused.", "It stays locked.", "The message reads well.")
        three = [{**ENTRIES[0], "line": line} for line in (1, 2, 3)]
        pick = random.Random(1792)
        for turn in range(20):
            codes = [pick.choice([0, 0, 1, 2, 137, "timeout"]) for _ in texts]
            with self.subTest(turn=turn, codes=codes):
                self.setUp()
                run = self.to_proof(entries=three)
                for at, code in enumerate(codes):
                    run = self.ran(run, f"hidden-{at}", code)
                proof = self.file("proof.md")
                problems = [line.removeprefix("- ").removesuffix(f" {NO_REASON}") for line in proof.splitlines() if ": its hidden test " in line]
                self.assertEqual((problems, proof.split("VERDICT: ")[1].strip()), one_at_a_time(codes, texts))


class RetriedBack(Hidden):
    def stopped(self):
        run = self.to_proof()
        run.stands, run.reason = "stop", "The proof stopped."
        self.engine.save(run)
        return run

    def test_a_proof_stop_sent_back_writes_the_hidden_tests_again_from_the_work_item_as_it_is(self):
        run = self.stopped()
        self.assertTrue(self.copy().exists())
        (self.kept() / "proof.md").write_text("old proof\n", encoding="utf-8")
        self.source.get = lambda key: WorkItem(key, "Title", "A rule settled later")
        run = self.engine.retry(run, "The rule changed", to="acceptance-tests")
        self.assertEqual((run.current["id"], run.stands), ("acceptance-tests", "working"))
        self.assertIn("A rule settled later", self.file("work-item.md"))
        self.assertIn("The rule changed", self.file("feedback.md"))
        self.assertFalse((self.kept() / "hidden-tests" / "tree").exists())
        self.assertFalse((self.kept() / "proof.md").exists())
        self.assertEqual(self.file("stale-1.proof.md"), "old proof\n")
        self.assertEqual(run.hidden_laid, [])
        self.assertEqual([(e["step"], e["sender"]) for e in self.engine.store.history() if e["type"] == "sent_to"], [("acceptance-tests", "proof")])

    NEW = [{"line": 1, "files": ["tests/test_new.py"], "test": "tests/test_new.py::test_new"}, {"line": 2, "reason": "No way to test it."}, ENTRIES[2]]

    def rewrite(self, run, entries=NEW):
        """The writer, sent back to, leaves these entries and finishes."""
        run = self.engine.retry(run, "The design changed.", to="acceptance-tests")
        self.write_tests(entries)
        self.set("tree", "tests", "test_new.py").write_text(f"def test_new():\n{CODE}  # new\n", encoding="utf-8")
        return self.finish_agent(run, run.step_agent, "acceptance-tests", "VERDICT: READY\n")

    def stop(self, run):
        run.stands, run.reason = "stop", "Stopped."
        self.engine.save(run)
        return run

    def set(self, *parts):
        return self.kept().joinpath("hidden-tests", *parts)

    def manifest(self, *parts):
        return json.loads(self.set(*parts, "manifest.json").read_text(encoding="utf-8"))["lines"]

    def test_a_fresh_writer_gets_the_plan_and_the_note_and_proof_runs_its_tests(self):
        run = self.engine.retry(self.stopped(), "The design changed.", to="acceptance-tests")
        self.assertTrue(run.step_agent.endswith("-acceptance-tests-2"), run.step_agent)
        prompt = self.tools.prompts[-1][1]
        for said in ("tasks.md", "feedback.md", str(self.set("earlier", "1"))):
            self.assertIn(said, prompt)
        self.write_tests(self.NEW)
        self.set("tree", "tests", "test_new.py").write_text("def test_new():\n    pass\n", encoding="utf-8")
        run = self.build(self.finish_agent(run, run.step_agent, "acceptance-tests", "VERDICT: READY\n"))
        self.assertEqual((run.phase, self.listed()), ("proof-hidden", ["tests/test_new.py::test_new"]))
        self.assertEqual([e["test"] for e in run.hidden_entries if "test" in e], ["tests/test_new.py::test_new"])

    def test_the_first_writing_gets_no_word_of_a_build_or_of_older_tests(self):
        self.to_build()
        [prompt] = [text for _, text in self.tools.prompts if "hidden-tests/manifest.json" in text]
        for said in ("before-build", "earlier", "The last tests are in"):
            self.assertNotIn(said, prompt)

    def test_a_writer_after_a_build_is_pointed_at_the_code_from_before_it(self):
        run = self.stopped()
        self.tools.built = True
        run = self.engine.retry(run, to="acceptance-tests")
        before = self.set("before-build")
        self.assertIn(f"only in `{before}`", self.tools.prompts[-1][1])
        self.assertIn("Never read the worktree", self.tools.prompts[-1][1])
        self.write_tests(ENTRIES)
        self.finish_agent(run, run.step_agent, "acceptance-tests", "VERDICT: READY\n")
        self.assertFalse(before.exists())

    def test_two_rewrites_keep_both_earlier_sets(self):
        run = self.rewrite(self.stopped())
        self.rewrite(self.stop(run), ENTRIES)
        self.assertEqual([self.manifest("earlier", "1"), self.manifest("earlier", "2"), self.manifest()], [ENTRIES, self.NEW, ENTRIES])
        self.assertTrue(self.set("earlier", "1", "tree", "tests", "test_lock.py").exists())

    def test_a_rewrite_stopped_or_retried_halfway_keeps_the_last_finished_set(self):
        run = self.engine.retry(self.stopped(), to="acceptance-tests")
        self.write_tests(self.NEW[1:])  # half a set, then the run stops
        self.engine.retry(self.stop(run))
        self.assertEqual((self.manifest("earlier", "1"), self.set("manifest.json").exists()), (ENTRIES, False))
        self.assertEqual([path.name for path in self.set("earlier").iterdir()], ["1"])

    def test_every_kept_set_is_refused_to_all_but_the_writer_after_a_restart_too(self):
        run = self.rewrite(self.stopped())
        self.tools.statuses[run.step_agent] = "idle"
        again = self.engine.start("repo", "DE-1", self.root, "main", run.pipeline, self.source, commands=run.commands, restart=True)
        self.assertEqual([self.manifest("earlier", "1"), self.manifest("earlier", "2")], [ENTRIES, self.NEW])
        self.assertEqual(list(self.kept().glob("hidden-tests-*")), [])
        denied = self.tools.launches[again.step_agent or again.agent].settings["permissions"]["deny"]
        folder = self.kept() / "hidden-tests"
        for rule in (f"Read(/{folder}/**)", f"Read(/{folder}-*/**)", "Bash(*hidden-tests*)"):
            self.assertIn(rule, denied)
            self.assertTrue(hidden.is_rule(rule), rule)

    def test_the_writers_report_may_not_quote_a_kept_test(self):
        run = self.engine.retry(self.stopped(), to="acceptance-tests")
        self.write_tests(self.NEW[1:])
        self.finish_agent(run, run.step_agent, "acceptance-tests", f"{CODE}\nVERDICT: READY\n")
        self.assertIn("take all test code out", self.tools.prompts[-1][1])

    def test_your_review_says_what_the_rewrite_did_to_each_done_lines_test(self):
        run = self.to_proof()
        self.assertNotIn("Hidden test ", self.engine.handover(run))
        run = self.rewrite(self.stop(run), [ENTRIES[0], {"line": 2, "reason": "No way."}, {"line": 3, "files": ["tests/test_new.py"], "test": "tests/test_new.py::test_new"}])
        said = self.engine.handover(run)
        for line in ("kept: A locked account is refused.", "removed: It stays locked.", "added: The message reads well."):
            self.assertIn(f"- Hidden test {line}", said)
        for secret in ("test_new", "test_lock", CODE.strip()):
            self.assertNotIn(secret, said)
        run = self.rewrite(self.stop(run), [{**ENTRIES[0], "test": "tests/test_lock.py"}, *ENTRIES[1:]])
        self.assertIn("- Hidden test changed: A locked account is refused.", self.engine.handover(run))

    def test_a_copy_the_new_tests_drop_is_gone_before_the_next_proof(self):
        run = self.stopped()
        run = self.engine.retry(run, to="acceptance-tests")
        run = self.finish_agent(run, run.step_agent, "acceptance-tests", "VERDICT: READY\n")
        self.assertFalse(self.copy("test_stays.py").exists())
        self.assertFalse(self.copy().exists())

    def test_a_bad_target_leaves_a_stopped_run_as_it_was(self):
        run = self.stopped()
        before, seen = (self.engine.store.load(run.repo, run.key), len(self.engine.store.history()))
        for to in ("nope", "proof", "ai-review"):
            with self.subTest(to), self.assertRaisesRegex(KeyError, "Choose from: tasks, acceptance-tests, build"):
                self.engine.retry(run, to=to)
        self.assertEqual((self.engine.store.load(run.repo, run.key), len(self.engine.store.history())), (before, seen))
        self.assertTrue(self.copy().exists())

    def test_a_running_run_takes_no_send_back(self):
        run = self.to_proof()
        with self.assertRaisesRegex(KeyError, "isn't stopped"):
            self.engine.retry(run, to="acceptance-tests")


if __name__ == "__main__":
    unittest.main()
