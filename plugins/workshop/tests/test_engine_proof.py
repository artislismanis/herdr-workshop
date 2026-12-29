import isolation  # noqa: F401
import json
import os
import shutil
import unittest
from unittest import mock

from fakes import SUMMARY, Case, WorkItem, edited, to_draft
from workshop.engine_base import CI_SETTLE, Stop, pr_text
from workshop.pipeline import load, prompt_text

WEAKENED = {
    "skip": "@unittest.skip('later')",
    "xfail": "@unittest.expectedFailure",
    "retry": "@flaky",
    "sleep": "time.sleep(1)",
}


PASSING = "| Keeps the lines | pass | `test_keeps` |\n| Says so | unverified | — |"
REVIEW = "## Findings\n\n## Needs you\n\nVERDICT: PASS\n"


NAMED = "\n\n## Regression test\n\nTest: tests/test_a.py::test_keeps\nFiles: tests/test_a.py"
TEST = f"{NAMED}\nCame back: no, searched the git log of `keeps`"


def built(rows=PASSING, regression=""):
    return f"## Acceptance criteria\n\n| Criterion | Status | Evidence |\n|---|---|---|\n{rows}{regression}\n\n## How to revert\n\nRevert the squash commit.\n"


def left_as_it_is(test, run):
    """The builder ends its short turn on the table without fixing it."""
    test.assertEqual(run.current["id"], "build")
    test.assertIn("table can't be used yet", test.tools.prompts[-1][1])
    test.tools.statuses[run.step_agent] = "idle"
    return test.engine.advance(run)


class Table(Case):
    writes_notes = True

    def to_proof(self, report=None):
        run = self.engine.start("repo", "DE-1", self.root, "main", to_draft("proof"), self.source)
        run = self.finish_agent(run, "ws-fd420d-de-1", "tasks", "VERDICT: READY\n")
        return self.finish_agent(run, run.step_agent, "build", built() if report is None else report)

    def file(self, name):
        return (self.kept() / name).read_text(encoding="utf-8")

    def goes_back(self, rows, form=True):
        """What the proof said, having sent this table's report back to the builder. A fault of form gets its short turn first."""
        run = self.to_proof(built(rows))
        if form:
            run = left_as_it_is(self, run)
        self.assertEqual((run.current["id"], run.stands), ("build", "working"))
        self.assertIn("The proof of the change didn't stand", self.tools.prompts[-1][1])
        self.assertIn(str(self.kept() / "proof.md"), self.tools.prompts[-1][1])
        self.assertIn("VERDICT: FAILED", self.file("proof.md"))
        return self.file("proof.md")

    def test_a_report_without_the_table_is_sent_back(self):
        run = left_as_it_is(self, self.to_proof("Done."))
        self.assertEqual(run.current["id"], "build")
        self.assertIn("has no table", self.file("proof.md"))
        self.assertFalse((self.kept() / "evidence.md").exists())

    def test_a_fail_row_is_sent_back_and_stops_after_two_rounds(self):
        failing = "| Keeps the lines | fail | `test_keeps` |"
        self.assertIn("Keeps the lines: the row says fail.", self.goes_back(failing, form=False))
        run = self.engine.store.load("repo", "DE-1")
        run = self.finish_agent(run, run.step_agent, "build", built(failing))
        run = self.finish_agent(run, run.step_agent, "build", built(failing))
        self.assertEqual((run.stands, run.current["id"]), ("stop", "proof"))
        self.assertIn("after 2 rounds", run.reason)

    def test_a_pass_with_no_evidence_is_sent_back(self):
        self.assertIn("Keeps the lines: a pass needs evidence.", self.goes_back("| Keeps the lines | pass | — |"))

    def test_an_unknown_status_is_sent_back(self):
        self.assertIn("the status is done", self.goes_back("| Keeps the lines | done | `test_keeps` |"))

    def test_a_fault_of_form_gets_one_short_turn_and_no_send_back(self):
        for name, report, fault in (("no table", "Done.", "has no table"), ("no rows", built(""), "has no rows"), ("no status", built("| Keeps the lines | | `x` |"), "the status is empty"), ("no evidence", built("| Keeps the lines | pass | |"), "a pass needs evidence")):
            with self.subTest(name):
                self.setUp()
                run = self.to_proof(report)
                builder, started, sent = run.step_agent, len(self.tools.started), self.tools.prompts[-1]
                self.assertEqual((run.current["id"], run.stands, sent[0]), ("build", "working", builder))
                for said in (fault, str(self.kept() / "build.md"), "`unverified`", "change no code", "has a `Finding` column", "says `fail`, `failed` or `unverified`"):
                    self.assertIn(said, sent[1])
                run = self.finish_agent(run, builder, "build", built())
                self.assertEqual(run.current["id"], "ai-review")
                self.assertEqual(len(self.tools.started), started + 1)  # the reviewer
                self.assertNotIn("proof", run.loops)
                self.assertFalse([e for e in self.engine.store.events(run) if e["type"] == "sent_to" or e.get("verdict") == "FAILED"])

    def test_a_fail_row_gets_no_short_turn_even_beside_a_fault_of_form(self):
        said = self.goes_back("| Keeps the lines | fail | `test_keeps` |\n| Says so | pass | |", form=False)
        self.assertIn("Keeps the lines: the row says fail.", said)
        self.assertIn("Says so: a pass needs evidence.", said)

    def test_a_run_with_no_proof_step_gets_no_short_turn(self):
        run = self.engine.start("repo", "DE-1", self.root, "main", to_draft(), self.source)
        run = self.finish_agent(run, "ws-fd420d-de-1", "tasks", "VERDICT: READY\n")
        run = self.finish_agent(run, run.step_agent, "build", "Done.")
        self.assertEqual(run.current["id"], "ai-review")
        self.assertFalse([text for _, text in self.tools.prompts if "table can't be used yet" in text])

    def test_a_second_table_reaches_neither_the_reviewer_nor_the_pull_request(self):
        text = built(PASSING + "\n\nEach finding of the review has a test:\n\n| Finding | Tests |\n|---|---|\n| F1 | `test_one` |\n| F2 | `test_two` |")
        run = self.to_proof(text)
        self.assertEqual(run.current["id"], "ai-review")
        self.assertIn("| Keeps the lines | `test_keeps` |", self.file("evidence.md"))
        self.assertNotIn("test_one", self.file("evidence.md"))
        described = self.kept() / "pr.md"
        described.write_text(f"DE-1 Keep the lines\n\n{SUMMARY.replace('Nothing.', 'One line.')}\n{built()}", encoding="utf-8")
        self.assertEqual(pr_text(described, "DE-1", [], text)[2], "")

    def test_a_failed_row_near_a_finding_column_is_sent_back(self):
        for name, table, said in (
            ("a criteria table with a finding column", "| Criterion | Status | Evidence | Finding |\n|---|---|---|---|\n| Says so | fail | `test_says` | F1 |", "Says so: the row says fail."),
            ("straight after the findings", "| Finding | Tests |\n|---|---|\n| F1 | `test_one` |\n| Says so | fail | `test_says` |", "Says so: the row says fail."),
            ("a row named finding over dashes", "| finding | fail | `test_says` |\n|---|---|---|", "finding: the row says fail."),
        ):
            with self.subTest(name):
                self.setUp()
                self.assertIn(said, self.goes_back(f"{PASSING}\n\n{table}", form=False))

    def test_a_good_table_moves_on_with_evidence_and_no_verdicts(self):
        run = self.to_proof()
        self.assertEqual(run.current["id"], "ai-review")
        self.assertIn("Result: the acceptance criteria table stands.", self.file("proof.md"))
        evidence = self.file("evidence.md")
        self.assertIn("| Keeps the lines | `test_keeps` |", evidence)
        self.assertIn("| Says so | none given |", evidence)
        self.assertNotRegex(evidence, r"\|\s*(pass|fail|unverified)\s*\|")
        self.assertNotIn("Status", evidence)
        self.assertIn("evidence.md", self.tools.prompts[-1][1])
        logged = [e for e in self.engine.store.events(run) if e["type"] == "proof"]
        self.assertEqual([e["unverified"] for e in logged], [1])

    def test_an_unverified_row_is_shown_to_you_once_and_sends_nothing_back(self):
        run = self.to_proof()
        run = self.finish_agent(run, run.step_agent, "ai-review", REVIEW)
        review = self.file("ai-review.md")
        self.assertIn("- Unverified: Says so", review)
        self.assertNotIn("Unverified: Keeps the lines", review)
        self.assertTrue(review.rstrip().endswith("VERDICT: PASS"))
        self.engine._say_unverified(run, next(s for s in run.pipeline["steps"] if s["id"] == "ai-review"))
        self.assertEqual(self.file("ai-review.md"), review)
        self.assertIn("- Unverified: Says so", self.engine.handover(run))
        self.assertEqual((run.stands, self.tools.created), ("finished", 1))

    def test_a_re_review_gets_the_disputes_without_the_verdicts(self):
        run = self.to_proof()
        blocking = "## Findings\n\n### F1 blocking: Lines are lost\n\nVERDICT: CHANGES_NEEDED\n"
        run = self.finish_agent(run, run.step_agent, "ai-review", blocking)
        self.assertFalse((self.kept() / "disputed.md").exists())
        run = self.finish_agent(run, run.step_agent, "build", built() + "\n## Disputed\n\n- F1: the caller keeps them\n")
        self.assertEqual(run.current["id"], "ai-review")
        self.assertEqual(self.file("disputed.md"), "## Disputed\n\n- F1: the caller keeps them\n")
        sent = self.tools.prompts[-1][1]
        self.assertIn(str(self.kept() / "disputed.md"), sent)
        self.assertNotIn("build.md", sent)

    def disputing(self, said):
        """A run with a security step too, whose builder has answered ai-review's blocking finding with these disputes."""
        pipeline = to_draft("proof")
        pipeline["steps"].append({"id": "security", "kind": "agent", "prompt": "security.md"})
        run = self.engine.start("repo", "DE-1", self.root, "main", pipeline, self.source)
        run = self.finish_agent(run, "ws-fd420d-de-1", "tasks", "VERDICT: READY\n")
        run = self.finish_agent(run, run.step_agent, "build", built())
        run = self.finish_agent(run, run.step_agent, "ai-review", "## Findings\n\n### F1 blocking: Lines are lost\n\nVERDICT: CHANGES_NEEDED\n")
        return self.finish_agent(run, run.step_agent, "build", built() + f"\n## Disputed\n\n{said}\n")

    def test_a_dispute_of_another_steps_finding_never_reaches_the_re_review(self):
        run = self.disputing("- F1 from security: not reachable")
        self.assertFalse((self.kept() / "disputed.md").exists())
        run = self.finish_agent(run, run.step_agent, "ai-review", "## Findings\n\n### F2 blocking: Still\n\nVERDICT: CHANGES_NEEDED\n")
        self.finish_agent(run, run.step_agent, "build", built() + "\n## Disputed\n\n- F1 from security: not reachable\n- F2 from ai-review: the caller keeps them\n")
        self.assertEqual(self.file("disputed.md"), "## Disputed\n\n- F2 from ai-review: the caller keeps them\n")

    def test_a_dispute_that_doesnt_clearly_name_another_step_is_kept(self):
        said = "\n".join(f"- F{n} from {who}: the caller keeps them" for n, who in enumerate(("ai review", "the ai-review step", "aireview", "AI review", "`ai-review`", "security-review"), 1))
        self.disputing(said)
        self.assertEqual(self.file("disputed.md"), f"## Disputed\n\n{said}\n")

    def test_another_steps_dispute_takes_its_indented_lines_with_it(self):
        self.disputing("- F1 from ai-review: the caller keeps them\n  in a list.\n- F1 from `Security`: not reachable:\n  nothing calls it.\n\n  - not even the tests.\n- F2: it's sorted")
        self.assertEqual(self.file("disputed.md"), "## Disputed\n\n- F1 from ai-review: the caller keeps them\n  in a list.\n- F2: it's sorted\n")

    def test_the_reviewer_gets_the_departures_without_the_verdicts(self):
        said = "\n## Departures\n\n- S3: a second parser, because the first can't stream.\n"
        run = self.to_proof(built() + said)
        self.assertEqual(self.file("departures.md"), said.lstrip())
        self.assertNotIn("build.md", self.tools.prompts[-1][1])
        run = self.finish_agent(run, run.step_agent, "ai-review", "## Findings\n\n### F1 blocking: Lines are lost\n\nVERDICT: CHANGES_NEEDED\n")
        (self.kept() / "departures.md").write_text("Stale.")
        run = self.finish_agent(run, run.step_agent, "build", built() + said.replace("S3", "S2"))
        self.assertEqual(run.current["id"], "ai-review")
        self.assertIn("- S2:", self.file("departures.md"))
        run = self.finish_agent(run, run.step_agent, "ai-review", "## Findings\n\n### F1 blocking: Lines are lost\n\nVERDICT: CHANGES_NEEDED\n")
        self.finish_agent(run, run.step_agent, "build", built())
        self.assertFalse((self.kept() / "departures.md").exists())

    def test_the_reviewer_gets_a_departure_from_the_plan_word_for_word(self):
        said = "\n## Departures\n\n- The plan said to keep a second list.\n  I filtered the first one instead:\n  - a second list can drift from it.\n"
        self.to_proof(built() + said)
        self.assertEqual(self.file("departures.md"), said.lstrip())

    def test_a_ci_fix_round_is_told_to_keep_the_table(self):
        run = self.engine.start("repo", "DE-1", self.root, "main", to_draft("proof", "ci"), self.source)
        run = self.finish_agent(run, "ws-fd420d-de-1", "tasks", "VERDICT: READY\n")
        run = self.finish_agent(run, run.step_agent, "build", built())
        run = self.finish_agent(run, run.step_agent, "ai-review", REVIEW)
        self.tools.ci = [{"name": "test", "state": "FAILURE", "link": "https://ci.test/1"}]
        self.now += CI_SETTLE + 1
        run = self.engine.advance(run)
        self.assertEqual(run.current["id"], "build")
        sent = self.tools.prompts[-1][1]
        self.assertIn("has `## Acceptance criteria` and `## How to revert`, both sections too", sent)
        self.assertIn(str(self.kept() / "build-1.md"), sent)  # the report it carries them over from
        run = self.finish_agent(run, run.step_agent, "build", built() + "\nVERDICT: RERUN\n")
        self.assertNotEqual(run.current["id"], "build")
        self.assertNotIn("proof", run.loops)
        self.assertEqual(len([e for e in self.engine.store.events(run) if e["type"] == "proof"]), 2)

    def test_the_copilot_fix_is_told_to_keep_the_table(self):
        self.assertIn("has `## Acceptance criteria` and `## How to revert`, both sections too", prompt_text("fix-copilot.md"))

    def test_a_held_proof_can_be_passed_by_hand(self):
        run = left_as_it_is(self, self.to_proof("Done."))
        for _ in range(2):  # each round of the builder gets its own short turn
            run = left_as_it_is(self, self.finish_agent(run, run.step_agent, "build", "Done."))
        self.assertEqual((run.stands, run.current["id"]), ("stop", "proof"))
        self.assertEqual(self.engine.accept(run).current["id"], "ai-review")


class Weakened(Case):
    writes_notes = True
    no_fresh_read = True

    def to_proof(self, *kept, bug="no"):
        run = self.engine.start("repo", "DE-1", self.root, "main", to_draft("proof", *kept), self.source, commands={"test": 'pytest "$TEST"'})
        run = self.finish_agent(run, "ws-fd420d-de-1", "tasks", f"Bug: {bug}\nVERDICT: READY\n")
        return self.finish_agent(run, run.step_agent, "build", built(regression=TEST))

    def assert_went_back(self, run, line):
        self.assertEqual((run.current["id"], run.stands), ("build", "working"))
        self.assertIn("The proof of the change didn't stand", self.tools.prompts[-1][1])  # fix-proof.md
        self.assertIn(f"`{line}`", (self.kept() / "proof.md").read_text(encoding="utf-8"))

    def test_each_weakening_sends_the_work_back(self):
        for kind, line in WEAKENED.items():
            with self.subTest(kind=kind):
                self.setUp()
                self.tools.test_diff = edited(line)
                self.assert_went_back(self.to_proof(), line)
                self.assertIn(f"tests/test_a.py: {kind} added to an existing test", (self.kept() / "proof.md").read_text(encoding="utf-8"))

    def test_each_weakening_blocks_a_bug_before_any_test_runs(self):
        for kind, line in WEAKENED.items():
            with self.subTest(kind=kind):
                self.setUp()
                self.tools.test_diff = edited(line)
                self.assert_went_back(self.to_proof(bug="yes"), line)
                self.assertEqual((self.tools.commands, self.tools.laid), ([], []))

    def test_a_passed_line_stays_passed_after_a_ci_fix_and_a_new_one_doesnt(self):
        line = WEAKENED["sleep"]
        self.tools.test_diff = edited(line)
        run = self.to_proof("ci")
        run = self.finish_agent(run, run.step_agent, "build", built())
        run = self.finish_agent(run, run.step_agent, "build", built())
        self.assertEqual((run.stands, run.current["id"]), ("stop", "proof"))
        run = self.engine.accept(run)
        self.assertEqual(run.current["id"], "ai-review")

        def ci_fix(run):
            run = self.finish_agent(run, run.step_agent, "ai-review", REVIEW)
            self.tools.ci = [{"name": "test", "state": "FAILURE", "link": "https://ci.test/1"}]
            self.now += CI_SETTLE + 1
            run = self.engine.advance(run)
            self.assertEqual(run.current["id"], "build")
            return self.finish_agent(run, run.step_agent, "build", built() + "\nVERDICT: RERUN\n")

        run = ci_fix(run)
        self.assertNotIn(run.current["id"], ("build", "proof"))
        self.assertEqual([e["state"] for e in self.engine.store.events(run) if e["type"] == "step" and e["step"] == "proof"][-1], "done")
        self.assertEqual(len([e for e in self.engine.store.events(run) if e["type"] == "proof"]), 4)
        for new in (WEAKENED["skip"], line):  # a second copy of the passed line is new too
            with self.subTest(new=new):
                self.setUp()
                self.tools.test_diff = edited(line)
                run = self.to_proof("ci")
                run = self.finish_agent(run, run.step_agent, "build", built())
                run = self.finish_agent(run, run.step_agent, "build", built())
                run = self.engine.accept(run)
                self.tools.test_diff = edited(line, new)
                run = ci_fix(run)
                self.assertEqual((run.current["id"], run.stands), ("proof", "stop"))  # the pass came after both rounds, so it's yours again
                self.assertEqual(run.flagged_tests, [f"tests/test_a.py: {new}"])


class Proving(Case):
    def setUp(self):
        super().setUp()
        self.marked = False  # the tracker calls it a bug
        self.source.get = lambda key: WorkItem(key, "Title", "Body", bug=self.marked)
        self.commands = {"test": 'pytest "$TEST"'}

    def to_proof(self, report=None, bug="yes"):
        run = self.engine.start("repo", "DE-1", self.root, "main", to_draft("proof"), self.source, commands=self.commands)
        run = self.finish_agent(run, "ws-fd420d-de-1", "tasks", f"Bug: {bug}\nVERDICT: READY\n")
        return self.finish_agent(run, run.step_agent, "build", built(regression=TEST) if report is None else report)

    def restart(self, **kwargs):
        return self.engine.start("repo", "DE-1", self.root, "main", to_draft("proof"), self.source, restart=True, commands=self.commands, **kwargs)

    def ran(self, run, side, code, output="ran"):
        """The test command ends, and the next look takes it in."""
        (self.kept() / f"proof-{side}.log").write_text(f"{output}\n", encoding="utf-8")
        (self.records() / f"proof-{side}.exit").write_text(f"{code}\n", encoding="utf-8")
        return self.engine.advance(run)

    def proved(self, base, head):
        return self.ran(self.ran(self.to_proof(), "base", base), "head", head)

    def past_the_limit(self, run):
        self.now += 45 * 60 + 1
        return self.engine.advance(run)

    def events(self, run, kind):
        return [e for e in self.engine.store.events(run) if e.get("held_as", e["type"]) == kind]

    def file(self, name):
        return (self.kept() / name).read_text(encoding="utf-8")

    def goes_back(self, run):
        """What the proof said, having sent the work back to the builder."""
        self.assertEqual((run.current["id"], run.stands), ("build", "working"))
        self.assertIn("The proof of the change didn't stand", self.tools.prompts[-1][1])
        return self.file("proof.md")


class Bugs(Proving):
    ASKED = ("Search the git log","functions your fix changes", "`Came back: no` and what you searched", "`Forms: <the new form>; <the form of the earlier fix>`", "`;` between them", "At least one is from the earlier fix.")

    def test_the_build_and_its_send_back_are_asked_for_an_earlier_fix(self):
        self.goes_back(self.to_proof(built()))
        sent = {name: (self.kept() / f"prompt-build-{name}.md").read_text(encoding="utf-8") for name in (1, 2)}
        self.assertIn("The proof of the change didn't stand", sent[2])  # fix-proof.md
        for name, prompt in sent.items():
            for words in self.ASKED:
                with self.subTest(prompt=name, words=words):
                    self.assertIn(words, prompt)

    def test_with_no_test_command_neither_prompt_asks_and_the_proof_is_unverified(self):
        self.commands = {}
        run = self.to_proof(built("| Keeps the lines | fail | `test_keeps` |"))
        self.goes_back(run)
        sent = [text for _, text in self.tools.prompts if "## Regression test" in text]
        self.assertEqual(len(sent), 2)  # build.md and fix-proof.md
        for prompt in sent:
            for absent in ("git log for", "Came back", "Forms:"):
                self.assertNotIn(absent, prompt)
        run = self.finish_agent(self.engine.store.load("repo", "DE-1"), run.step_agent, "build", built())
        self.assertEqual(run.current["id"], "ai-review")
        self.assertEqual([e["verdict"] for e in self.engine.store.events(run) if e.get("step") == "proof" and e.get("state") == "done"][-1], "UNVERIFIED")

    def test_a_missing_came_back_line_is_sent_back_before_any_test_runs(self):
        said = self.goes_back(self.to_proof(built(regression=NAMED)))
        self.assertIn("needs a `Came back:` line", said)
        self.assertEqual((self.tools.commands, self.tools.laid), ([], []))

    def test_no_regression_test_at_all_is_told_of_every_line_at_once(self):
        said = self.goes_back(self.to_proof(built()))
        for line in ("`Test:`", "`Files:`", "`Came back:`"):
            self.assertIn(line, said)

    def test_a_named_fix_needs_two_forms_before_the_test_runs(self):
        for forms, fault in (("", "add a `Forms:` line"), ("\nForms: a bare line, a bold one", "has 1. Put `;` between them")):
            with self.subTest(forms=forms):
                self.setUp()
                said = self.goes_back(self.to_proof(built(regression=f"{NAMED}\nCame back: #12 (abc123){forms}")))
                self.assertIn(fault, said)
                self.assertEqual(self.tools.commands, [])

    def test_a_named_fix_with_two_forms_runs_the_test_and_the_reviewer_gets_both_lines(self):
        lines = "- **came back:** #12 (abc123)\n- **Forms:** a bare line; a bold one"
        run = self.to_proof(built(regression=f"{NAMED}\n{lines}"))
        self.assertEqual(run.phase, "proof-base")
        run = self.ran(self.ran(run, "base", 1), "head", 0)
        self.assertEqual(run.current["id"], "ai-review")
        evidence = self.file("evidence.md")
        self.assertIn(f"## Earlier fix, as the builder says\n\n{lines}", evidence)
        self.assertNotIn("Status", evidence)
        self.assertNotRegex(evidence, r"\|\s*(pass|fail|unverified)\s*\|")

    def test_work_that_isnt_a_bug_needs_neither_line(self):
        run = self.to_proof(built(), bug="no")
        self.assertEqual(run.current["id"], "ai-review")
        self.assertNotIn("Came back", self.file("proof.md") + self.file("evidence.md"))

    def test_a_report_from_before_the_line_goes_back_once_and_then_passes(self):
        run = self.to_proof(built(regression=NAMED))
        self.goes_back(run)
        run = self.finish_agent(run, run.step_agent, "build", built(regression=TEST))
        self.assertEqual((run.phase, run.loops["proof"]), ("proof-base", 1))

    def test_a_line_still_missing_after_two_rounds_stops_and_can_be_passed(self):
        self.tools.writes_notes = True  # the second send-back asks for a design note
        run = self.to_proof(built(regression=NAMED))
        for _ in range(2):
            run = self.finish_agent(run, run.step_agent, "build", built(regression=NAMED))
        self.assertEqual((run.stands, run.current["id"]), ("stop", "proof"))
        self.assertEqual(self.engine.accept(run).current["id"], "ai-review")

    def test_the_builder_is_given_the_test_command_to_try_its_name_in(self):
        self.to_proof()
        prompt = self.tools.prompts[-1][1]
        self.assertIn('The repo\'s `test` command is `pytest "$TEST"`. Put your test\'s name in place of `$TEST` and run it once.', prompt)
        self.assertNotIn("{named-test}", prompt)

    def test_a_repo_with_no_test_command_gets_neither_command_nor_instruction(self):
        self.commands = {}
        self.to_proof()
        prompt = next(text for _, text in self.tools.prompts if "## Regression test" in text)
        for absent in ("`test` command is", "in place of `$TEST`", "{named-test}"):
            self.assertNotIn(absent, prompt)

    def test_a_bug_without_a_regression_test_blocks_whoever_says_its_a_bug(self):
        for marked, said in ((True, "no"), (False, "yes")):
            with self.subTest(marked=marked, said=said):
                self.setUp()
                self.marked = marked
                self.assertIn("no `## Regression test`", self.goes_back(self.to_proof(built(), bug=said)))
                self.assertEqual("The tracker marks this work item a bug." in self.file("work-item.md"), marked)

    def test_work_that_isnt_a_bug_runs_no_test(self):
        run = self.to_proof(bug="no")
        self.assertEqual(run.current["id"], "ai-review")
        self.assertEqual((self.tools.commands, self.tools.laid), ([], []))

    def test_the_task_list_rewritten_after_the_tasks_step_still_needs_the_proof(self):
        run = self.engine.start("repo", "DE-1", self.root, "main", to_draft("proof"), self.source, commands=self.commands)
        run = self.finish_agent(run, "ws-fd420d-de-1", "tasks", "Bug: yes\nVERDICT: READY\n")
        (self.kept() / "tasks.md").write_text("Bug: no\nVERDICT: READY\n", encoding="utf-8")
        run = self.finish_agent(run, run.step_agent, "build", built())
        self.assertIn("no `## Regression test`", self.goes_back(run))

    def back_to_build(self, run):
        """The findings wait for the checks to settle, then go to the builder."""
        run = self.finish_agent(run, run.step_agent, "ai-review", "## Findings\n\n### F1 blocking: Lines are lost\n\nVERDICT: CHANGES_NEEDED\n")
        self.assertEqual(run.current["id"], "ai-review")
        self.now += CI_SETTLE + 1
        return self.engine.advance(run)

    def test_a_solo_run_proves_its_bug_and_fixes_it_in_the_one_agent(self):
        with mock.patch.dict(os.environ, {"WORKSHOP_PIPELINES": str(self.root / "none")}):
            pipeline = load("delivery-solo")
        said = "\n## Departures\n\n- The plan said two lists, and one does it.\n"
        run = self.engine.start("repo", "DE-1", self.root, "main", pipeline, self.source, commands=self.commands)
        run = self.finish_agent(run, "ws-fd420d-de-1", "tasks", "Bug: yes\n\nVERDICT: READY\n")
        self.assertTrue(run.bug)
        self.assertEqual((run.current["id"], run.step_agent, self.tools.started), ("build", "", ["ws-fd420d-de-1"]))
        run = self.finish_agent(run, "ws-fd420d-de-1", "build", built(regression=TEST) + said)
        run = self.ran(self.ran(run, "base", 1), "head", 0)
        self.assertEqual(run.current["id"], "ai-review")
        self.assertEqual([(e["bug"], e["skipped"], e["base"], e["head"]) for e in self.events(run, "proof")], [(True, False, "1", "0")])
        self.assertEqual(self.file("departures.md"), said.lstrip())
        run = self.back_to_build(run)
        self.assertEqual((run.current["id"], self.tools.prompts[-1][0]), ("build", "ws-fd420d-de-1"))

    def test_a_solo_run_gives_each_step_its_own_kind_of_token_in_either_order(self):
        self.tools.read_token = "t"
        with mock.patch.dict(os.environ, {"WORKSHOP_PIPELINES": str(self.root / "none")}):
            pipeline = load("delivery-solo")
        run = self.engine.start("repo", "DE-1", self.root, "main", pipeline, self.source, commands=self.commands)
        self.assertEqual(self.tools.kinds, [("start", False)])  # tasks is read-only in `delivery`, and a builder here
        run = self.finish_agent(run, "ws-fd420d-de-1", "tasks", "VERDICT: READY\n")
        self.assertEqual(self.tools.started, ["ws-fd420d-de-1"])  # the same kind, so the same agent
        run = self.finish_agent(run, "ws-fd420d-de-1", "build", built())
        run = self.ran(self.ran(run, "base", 1), "head", 0)
        self.assertEqual((run.current["id"], self.tools.kinds[-1], json.loads(self.tools.local)["env"]), ("ai-review", ("start", True), {"GH_TOKEN": "read"}))
        run = self.back_to_build(run)
        self.assertEqual((run.current["id"], self.tools.kinds[-1], self.tools.started.count("ws-fd420d-de-1")), ("build", ("start", False), 2))  # the reviewer left the other kind's token in the file
        self.assertEqual(self.tools.local, self.engine.store.read("local-settings.json")[run.worktree]["wrote"])
        self.assertEqual(json.loads(self.tools.local)["env"], {"GH_TOKEN": "build"})

    def test_a_solo_agent_that_started_with_the_read_token_starts_again_once_the_key_is_gone(self):
        self.tools.read_token = "t"
        with mock.patch.dict(os.environ, {"WORKSHOP_PIPELINES": str(self.root / "none")}):
            pipeline = load("delivery-solo")
        run = self.engine.start("repo", "DE-1", self.root, "main", pipeline, self.source, commands=self.commands)
        run.agent_kind = "read"
        self.engine.save(run)
        self.tools.read_token = ""
        run = self.finish_agent(run, "ws-fd420d-de-1", "tasks", "VERDICT: READY\n")
        self.assertEqual((run.current["id"], self.tools.started, run.agent_kind), ("build", ["ws-fd420d-de-1"] * 2, ""))

    def test_a_solo_run_tells_the_builder_the_work_item_changed_when_work_is_sent_back_after_the_reviewer_saw_the_line(self):
        with mock.patch.dict(os.environ, {"WORKSHOP_PIPELINES": str(self.root / "none")}):
            pipeline = load("delivery-solo")
        run = self.engine.start("repo", "DE-1", self.root, "main", pipeline, self.source, commands=self.commands)
        run = self.finish_agent(run, "ws-fd420d-de-1", "tasks", "Bug: yes\n\nVERDICT: READY\n")
        run.work_item_changed = True  # set while it builds, as apply does
        self.engine.save(run)
        run = self.finish_agent(run, "ws-fd420d-de-1", "build", built(regression=TEST))
        run = self.ran(self.ran(run, "base", 1), "head", 0)
        self.assertEqual(run.current["id"], "ai-review")
        self.assertIn("work-item.md` changed", (self.kept() / "prompt-ai-review-1.md").read_text(encoding="utf-8"))
        self.assertTrue(self.engine.store.load("repo", "DE-1").work_item_changed)  # the agent that read the old brief hasn't been told
        run = self.back_to_build(run)
        self.assertEqual(run.current["id"], "build")
        self.assertIn("work-item.md` changed", (self.kept() / "prompt-build-2.md").read_text(encoding="utf-8"))
        self.assertFalse(self.engine.store.load("repo", "DE-1").work_item_changed)

    def test_a_tasks_step_passed_by_hand_still_says_its_a_bug(self):
        run = self.start()
        (self.kept() / "tasks.md").write_text("Bug: yes\n", encoding="utf-8")
        self.tools.statuses["ws-fd420d-de-1"] = "idle"
        run = self.engine.advance(run)  # asks for the verdict line first
        self.tools.statuses["ws-fd420d-de-1"] = "idle"
        run = self.engine.advance(run)
        self.assertEqual(run.stands, "stop")
        self.assertTrue(self.engine.accept(run).bug)

    def test_a_redo_from_after_the_tasks_still_needs_the_proof(self):
        self.to_proof()
        run = self.restart(at=1)
        self.assertEqual((run.bug, run.current["id"]), (True, "build"))
        run = self.finish_agent(run, run.step_agent or run.agent, "build", built())
        self.assertIn("no `## Regression test`", self.goes_back(run))

    def test_a_listed_file_that_isnt_there_blocks(self):
        self.tools.missing = ["tests/test_a.py"]
        self.assertIn("lists tests/test_a.py", self.goes_back(self.to_proof()))
        self.assertEqual(self.tools.laid, [])

    def test_a_file_of_yours_where_the_base_has_one_stops_the_run_before_anything_is_laid(self):
        self.tools.blocked = ["config.json"]
        run = self.to_proof()
        self.assertEqual((run.stands, run.proof_laid, self.tools.laid, self.tools.commands), ("stop", False, [], []))
        self.assertIn("config.json", run.reason)
        self.tools.blocked = []
        self.assertEqual(self.engine.retry(run).phase, "proof-base")

    def test_red_at_the_base_and_green_with_the_change_passes(self):
        run = self.to_proof()
        self.assertEqual((run.phase, self.tools.laid, self.tools.commands), ("proof-base", ["base-tree"], ['pytest "$TEST"']))
        self.assertEqual(self.tools.envs[-1]["TEST"], "tests/test_a.py::test_keeps")
        run = self.ran(run, "base", 1, "AssertionError: lost a line")
        self.assertEqual((run.phase, self.tools.laid, run.proof_laid), ("proof-head", ["base-tree", "head-tree"], False))
        run = self.ran(run, "head", 0)
        self.assertEqual(run.current["id"], "ai-review")
        proof = self.file("proof.md")
        for words in ("Result: red at the base, green with the change.", "AssertionError: lost a line", "exit code 1", "exit code 0", "VERDICT: PASS"):
            self.assertIn(words, proof)
        evidence = self.file("evidence.md")
        self.assertIn("| Keeps the lines | `test_keeps` |", evidence)
        self.assertIn("AssertionError: lost a line", evidence)
        self.assertNotRegex(evidence, r"\|\s*(pass|fail|unverified)\s*\|")
        self.assertNotIn("Status", evidence)
        logged = self.events(run, "proof")[0]
        self.assertEqual((logged["bug"], logged["base"], logged["head"], logged["skipped"]), (True, "1", "0", False))
        self.assertIn("evidence.md", self.tools.prompts[-1][1])

    def test_a_report_rewritten_during_the_base_run_cant_swap_the_test(self):
        run = self.to_proof()
        other = "\n\n## Regression test\n\nTest: tests/test_b.py::other\nFiles: tests/test_b.py"
        (self.kept() / "build.md").write_text(built(regression=other), encoding="utf-8")
        self.ran(self.ran(run, "base", 1), "head", 0)
        self.assertEqual([env["TEST"] for env in self.tools.envs], ["tests/test_a.py::test_keeps"] * 2)
        proof = self.file("proof.md")
        self.assertIn("TEST=tests/test_a.py::test_keeps", proof)
        self.assertNotIn("test_b", proof)

    def test_green_at_the_base_blocks(self):
        self.assertIn("proves nothing", self.goes_back(self.proved(0, 0)))

    def test_red_with_the_change_blocks(self):
        self.assertIn("fails, with exit code 2", self.goes_back(self.proved(1, 2)))

    def test_a_base_run_past_its_limit_is_red_and_marked_so(self):
        run = self.past_the_limit(self.to_proof())
        self.assertEqual((run.phase, self.tools.stopped), ("proof-head", [4242]))
        run = self.ran(run, "head", 0)
        self.assertIn("ran past its time limit at the base", self.file("proof.md"))
        self.assertEqual(self.events(run, "proof")[0]["base"], "timeout")

    def test_a_base_run_that_was_killed_isnt_counted_red(self):
        run = self.to_proof()
        run.ruled["proof:process died"] = 1  # the rule has had its go
        self.tools.dead = {4242}
        run = self.past_the_limit(run)
        self.assertEqual((run.stands, run.proof_laid, self.tools.laid[-1], self.tools.stopped), ("stop", False, "head-tree", []))
        self.assertIn("ended without a readable exit code", run.reason)
        self.tools.dead = set()
        self.assertEqual(self.engine.retry(run).phase, "proof-base")

    def test_an_exit_file_with_no_code_in_it_is_never_a_result(self):
        for side in ("base", "head"):
            for said in ("", "\0\0"):
                with self.subTest(side=side, said=said):
                    self.setUp()
                    run = self.to_proof()
                    if side == "head":
                        run = self.ran(run, "base", 1)
                    (self.records() / f"proof-{side}.exit").write_text(said, encoding="utf-8")
                    run = self.engine.advance(run)  # the command is still there, so it may be mid-write
                    self.assertEqual((run.stands, run.phase), ("working", f"proof-{side}"))
                    run.ruled["proof:process died"] = 1  # the rule has had its go
                    self.tools.dead = {4242}
                    run = self.engine.advance(run)
                    self.assertEqual((run.stands, run.proof_laid, self.tools.laid[-1]), ("stop", False, "head-tree"))
                    self.assertIn("without a readable exit code", run.reason)

    def test_an_exit_file_still_empty_past_the_limit_isnt_a_timeout(self):
        run = self.to_proof()
        (self.records() / "proof-base.exit").write_text("", encoding="utf-8")
        run = self.past_the_limit(run)
        self.assertEqual((run.stands, self.tools.stopped, len(self.tools.commands)), ("stop", [4242], 1))

    def test_a_base_result_emptied_during_the_head_run_stops(self):
        run = self.ran(self.to_proof(), "base", 0)
        (self.records() / "proof-base.exit").write_text("", encoding="utf-8")
        run = self.ran(run, "head", 0)
        self.assertEqual((run.stands, run.current["id"]), ("stop", "proof"))
        self.assertIn("base run no longer has a readable exit code", run.reason)

    def test_the_repos_qa_minutes_limit_each_run(self):
        self.engine.qa_minutes_for = lambda run: 90
        self.to_proof()
        self.assertEqual(self.tools.limits[-1][0], 90 * 60)

    def test_without_a_test_command_the_proof_is_unverified_and_the_run_goes_on(self):
        def no_git(*args):
            raise AssertionError("no git work without a test command")

        self.commands, self.tools.proof_snapshot = {}, no_git  # the base and its trees are only made from a snapshot
        run = self.to_proof(built())  # no regression test is asked for either
        self.assertEqual(run.current["id"], "ai-review")
        self.assertEqual((self.tools.commands, self.tools.laid), ([], []))
        self.assertIn("Result: unverified", self.file("proof.md"))
        self.assertIn("Result: unverified", self.file("evidence.md"))  # the reviewer is told no test ran
        self.assertTrue(self.events(run, "proof")[0]["skipped"])
        self.assertIn("UNVERIFIED", [e.get("verdict") for e in self.events(run, "step")])
        run = self.finish_agent(run, run.step_agent, "ai-review", REVIEW)
        review = self.file("ai-review.md")
        self.assertIn("- Unverified: Says so", review)
        self.assertIn("proof didn't run", review)
        handover = self.engine.handover(run)
        self.assertIn("- Unverified: Says so", handover)
        self.assertIn("- Unverified: the bug's red-to-green proof didn't run", handover)

    def test_a_bad_table_is_still_sent_back_without_a_test_command(self):
        self.commands = {}
        run = left_as_it_is(self, self.to_proof("Done."))
        self.assertIn("has no table", self.goes_back(run))
        self.assertIn("FAILED", [e.get("verdict") for e in self.events(run, "step")])

    def test_the_shipped_proof_step_sends_a_failure_to_the_builder(self):
        self.assertEqual(next(s for s in load("delivery")["steps"] if s["id"] == "proof")["then"]["FAILED"]["goto"], "build")


class Interrupted(Proving):
    """The base's files never outlive the base run, whatever stops it."""

    def unrestored(self):
        """A run held with the base's files still laid, as putting them back failed."""
        run = self.to_proof()
        self.tools.lay_fails = True
        run = self.ran(run, "base", 1)
        self.tools.lay_fails = False
        return run

    def test_a_look_while_the_base_run_goes_on_leaves_it_be(self):
        run = self.to_proof()
        run = self.fresh_engine().advance(run)
        self.assertEqual((run.phase, run.proof_laid, self.tools.laid), ("proof-base", True, ["base-tree"]))

    def test_the_tests_pid_is_saved_as_soon_as_it_starts(self):
        logged = self.engine.store.event

        def dies(run, kind, **fields):
            if run.phase == "proof-base":
                raise KeyboardInterrupt  # the tick is killed just after the test began
            logged(run, kind, **fields)

        self.engine.store.event = dies
        with self.assertRaises(KeyboardInterrupt):
            self.to_proof()
        run = self.engine.store.load("repo", "DE-1")
        self.assertEqual((run.phase, run.command_pid, run.proof_laid), ("proof-base", 4242, True))

    def test_a_tick_that_died_before_the_test_began_puts_the_files_back_first(self):
        run = self.to_proof()
        run.phase, run.command_pid = "", 0
        run = self.fresh_engine().advance(run)
        self.assertEqual(self.tools.laid, ["base-tree", "head-tree", "base-tree"])
        self.assertEqual(run.phase, "proof-base")

    def test_a_run_that_changes_files_stops_with_both_trees(self):
        run = self.to_proof()
        self.tools.proof_trees, self.tools.touched_files = ["other-tree"], ["coverage.xml"]
        run = self.ran(run, "base", 1)
        self.assertEqual((run.stands, run.proof_laid), ("stop", False))
        for words in ("coverage.xml", "head-tree", "other-tree", "git show head-tree:<path>", "would land in the PR"):
            self.assertIn(words, run.reason)

    def test_an_edit_made_while_the_base_was_laid_stops_and_names_where_its_kept(self):
        for dead in (set(), {4242}):
            with self.subTest(dead=dead):
                self.setUp()
                run = self.to_proof()
                self.tools.edited_under, self.tools.dead = [("add.py", "1a2b3c"), ("gone.txt", "")], dead
                run = self.past_the_limit(run) if dead else self.ran(run, "base", 1)
                self.assertEqual((run.stands, run.proof_laid, self.tools.laid[-1], len(self.tools.commands)), ("stop", False, "head-tree", 1))
                for words in ("add.py (blob 1a2b3c)", "gone.txt (gone)", "git cat-file -p <blob> > <path>"):
                    self.assertIn(words, run.reason)

    def test_a_stop_during_the_base_run_puts_the_files_back_and_a_pass_moves_on_with_them(self):
        def fails(pid, started=""):
            raise OSError("not allowed")

        run = self.to_proof()
        self.tools.stop_command = fails  # past its limit, and it can't be stopped
        run = self.past_the_limit(run)
        self.assertEqual((run.stands, run.proof_laid, self.tools.laid[-1]), ("stop", True, "base-tree"))
        del self.tools.stop_command
        run = self.engine.accept(run)
        self.assertEqual((run.current["id"], run.proof_laid, self.tools.laid[-1], self.tools.stopped), ("ai-review", False, "head-tree", [4242]))
        self.assertEqual(self.tools.stopped_started, ["began-1"])  # by the restore

    def test_a_test_past_its_limit_is_looked_for_and_stopped_by_its_start_time(self):
        run = self.past_the_limit(self.to_proof())
        self.assertEqual((self.tools.running_started[0], self.tools.stopped_started), ((4242, "began-1"), ["began-1"]))

    def test_a_stop_just_after_the_test_began_ends_it_by_its_start_time(self):
        logged = self.engine.store.event

        def fails(run, kind, **fields):
            if run.phase == "proof-base":
                raise OSError("disk full")
            logged(run, kind, **fields)

        self.engine.store.event = fails
        run = self.to_proof()
        self.assertEqual((run.stands, run.command_pid, run.command_started, self.tools.stopped_started), ("stop", 0, "", ["began-1"]))

    def test_a_checkout_that_goes_mid_test_stops_it_by_its_start_time(self):
        run = self.to_proof()
        shutil.rmtree(run.worktree)
        self.engine.advance(run)
        self.assertEqual(self.tools.stopped_started[:1], ["began-1"])

    def test_an_error_mid_proof_puts_the_files_back_before_stopping(self):
        def fails(*args, **kwargs):
            raise OSError("no sh")

        self.tools.start_command = fails
        run = self.to_proof()
        self.assertEqual((run.stands, run.proof_laid, self.tools.laid), ("stop", False, ["base-tree", "head-tree"]))

    def test_files_that_cant_be_put_back_are_never_read_or_committed(self):
        run = self.to_proof()
        self.tools.lay_fails = True
        run = self.ran(run, "base", 1)
        self.assertEqual((run.stands, run.proof_laid), ("stop", True))
        self.assertIn("git checkout head-tree -- .", run.reason)
        with self.assertRaises(Stop):
            self.engine._commit(run, self.tools.work, "DE-1")
        commits = list(self.tools.commits)
        run = self.engine.accept(run)
        self.assertEqual((run.stands, self.tools.commits), ("stop", commits))
        self.assertIn("Putting the change's files back", run.reason)
        self.tools.lay_fails = False
        run = self.engine.retry(run)
        self.assertEqual((run.stands, run.proof_laid, self.tools.laid[-1]), ("working", False, "head-tree"))

    def test_dropping_a_run_puts_the_files_back(self):
        self.engine.drop(self.unrestored())
        self.assertEqual(self.tools.laid[-1], "head-tree")

    def test_a_restart_puts_the_files_back(self):
        self.unrestored()
        self.assertFalse(self.restart().proof_laid)
        self.assertEqual(self.tools.laid, ["base-tree", "head-tree"])

    def test_a_fix_whose_pr_ended_puts_the_files_back(self):
        run = self.unrestored()
        run.fixing, run.pr = True, "https://example.test/pr/1"
        self.engine.save(run)
        self.engine._end_fixes(run.pr, "merged")
        self.assertEqual(self.tools.laid[-1], "head-tree")

    def test_a_stacked_branch_isnt_moved_while_a_test_runs(self):
        run = self.ran(self.to_proof(), "base", 1)
        run.below = "DE-0"
        self.engine.store.exists = lambda repo, key: self.fail("it went on to move the branch")
        self.assertEqual(run.phase, "proof-head")
        self.engine.restack(run)

    def test_a_worktree_that_went_stops_the_test_and_needs_no_restore(self):
        def fails(*args, **kwargs):
            raise OSError("disk full")

        run = self.to_proof()
        shutil.rmtree(run.worktree)
        self.tools.worktree = fails
        run = self.engine.advance(run)
        self.assertEqual((run.stands, run.worktree, run.proof_laid, self.tools.stopped), ("stop", "", False, [4242]))
        self.engine.drop(run)
        self.assertEqual(self.tools.laid, ["base-tree"])

    def test_an_empty_worktree_is_never_restored_into(self):
        for stop in ("drop", "restart"):
            with self.subTest(stop=stop):
                self.setUp()
                run = self.unrestored()
                run.worktree = ""
                self.engine.save(run)
                if stop == "drop":
                    self.engine.drop(run)
                else:
                    self.restart()
                self.assertEqual(self.tools.laid, ["base-tree"])


if __name__ == "__main__":
    unittest.main()
