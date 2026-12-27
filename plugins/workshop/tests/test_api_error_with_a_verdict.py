"""A step with a verdict, cut off by an API error with its report begun, runs again once or stops, whatever its report says."""

import isolation  # noqa: F401
import json
import random
import time
import unittest
from unittest import mock

from workshop import transcripts
from workshop.pipeline import expand, validate
from fakes import Case

HALF = "## Goal\n\nHalf of it.\n"
WHOLE = f"{HALF}\nVERDICT: READY\n"
PASSES = "## Findings\n\nVERDICT: PASS\n"
BLOCKS = "## Findings\n\n### F1 blocking: A fault\n\nIn a.py:3.\nTraced to: build\n\nVERDICT: CHANGES_NEEDED\n"
ROWS = "## Criteria\n\n| # | Criterion | Status | Capture | What was seen |\n|---|---|---|---|---|\n| 1 | It saves | shown | `a.png` | it saved |\n\nVERDICT: PASS\n"
TALK = {"name": "x", "steps": [{"id": "talk", "kind": "agent", "prompt": "tasks.md", "interactive": True, "verdict": ["READY"]}]}


def reply(text="Done.", **more):
    return {"type": "assistant", "message": {"id": "m", "content": [{"type": "text", "text": text}]}} | more


PASSING = reply("API Error: Overloaded", error="server_error", isApiErrorMessage=True)
LASTING = reply("API Error: 401 login", error="authentication_failed", isApiErrorMessage=True, apiErrorStatus=401)
LIMIT = reply("You've hit your limit.", error="rate_limit", isApiErrorMessage=True, apiError="usage_limit_reached", apiErrorStatus=429)
NOTICE = {"type": "system", "subtype": "informational", "content": "Usage limit reached"}
PERSON = {"type": "user", "message": {"content": "Go on."}}


class CutOff(Case):
    def setUp(self):
        super().setUp()
        self.folder = self.root / "transcripts"
        self.folder.mkdir()
        patch = mock.patch("workshop.transcripts.transcripts", lambda work: self.folder)
        patch.start()
        self.addCleanup(patch.stop)
        self.tools.api_error = transcripts.api_error

    def ends(self, run, report, *lines):
        """The turn ends with this report, and these lines in its transcript a second apart."""
        (self.kept() / f"{run.current['id']}.md").write_text(report, encoding="utf-8")
        return self.says(run, *lines)

    def says(self, run, *lines):
        stamped = [line | {"timestamp": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(self.now + n))} for n, line in enumerate(lines, 1)]
        (self.folder / f"s{int(self.now)}.jsonl").write_text("\n".join(map(json.dumps, stamped)), encoding="utf-8")
        self.now += len(lines) + 1
        self.tools.statuses[run.step_agent or run.agent] = "idle"
        return self.engine.advance(run)

    def later(self, run, seconds=60):
        self.now += seconds
        return self.engine.advance(run)

    def ruled(self):
        return [(e["step"], e["rule"]) for e in self.engine.store.history() if e["type"] == "rule_retried"]

    def counts(self):
        return len(self.tools.started), len(self.tools.prompts), self.ruled()

    def at(self, step):
        run = self.start()
        return run if step == "tasks" else self.finish_agent(run, run.agent, "tasks", "VERDICT: READY\n")

    def test_it_runs_again_after_a_minute_from_its_full_prompt(self):
        for report in (HALF, WHOLE):
            with self.subTest(report=report):
                self.setUp()
                run = self.start()
                first = self.tools.prompts[-1][1]
                run = self.ends(run, report, reply(), PASSING)
                self.assertEqual((run.stands, run.current["id"], len(self.tools.prompts), self.ruled()), ("working", "tasks", 1, [("tasks", "API error")]), run.reason)
                run = self.later(run)
                self.assertEqual((run.phase, len(self.tools.prompts), self.ruled()), ("prompted", 2, [("tasks", "API error")]))
                self.assertEqual(self.tools.prompts[-1][1].replace("tasks-2.md", "tasks-1.md"), first)  # only the prompt's own name moves on
                self.assertEqual((self.kept() / "tasks-1.md").read_text(encoding="utf-8"), report)
                self.assertFalse((self.kept() / "tasks.md").exists())
                self.assertEqual(self.ends(run, WHOLE, reply()).current["id"], "build")

    def test_a_second_passing_error_stops(self):
        for report in (HALF, WHOLE):
            with self.subTest(report=report):
                self.setUp()
                run = self.later(self.ends(self.start(), report, PASSING))
                before = self.counts()
                run = self.ends(run, report, PASSING)
                self.assertEqual((run.stands, run.current["id"], run.reason_code, run.reason), ("stop", "tasks", "report", "tasks was cut off by a passing API error with its report begun, so tasks.md can be half done: API Error: Overloaded"))
                self.assertEqual(self.counts(), before)

    def test_an_error_that_wont_pass_stops_at_once(self):
        for report in (HALF, WHOLE):
            with self.subTest(report=report):
                self.setUp()
                run = self.ends(self.start(), report, LASTING)
                self.assertEqual((run.stands, run.current["id"], run.reason_code, self.ruled()), ("stop", "tasks", "report", []))
                self.assertIn("tasks was cut off by an API error with its report begun", run.reason)

    def test_the_usage_limit_stops_a_report_with_no_verdict_and_no_other(self):
        for lines in ((LIMIT,), (LIMIT, NOTICE), (NOTICE,)):
            for report in (HALF, WHOLE):
                with self.subTest(lines=lines, report=report):
                    self.setUp()
                    run = self.ends(self.start(), report, *lines)
                    if report == WHOLE:
                        self.assertEqual(run.current["id"], "build", run.reason)
                        continue
                    self.assertEqual((run.stands, run.reason_code, run.reason), ("stop", "report", "tasks was cut off by the usage limit with its report begun, so tasks.md can be half done. Retry it after the reset."))
                    self.assertEqual((len(self.tools.prompts), self.ruled()), (1, []))

    def test_a_passing_error_counts_even_with_a_limit_notice_after_it(self):
        run = self.ends(self.start(), WHOLE, PASSING, NOTICE)
        self.assertEqual((run.current["id"], self.ruled()), ("tasks", [("tasks", "API error")]), run.reason)

    def test_a_turn_that_ends_by_itself_with_no_verdict_is_asked_for_it_once(self):
        run = self.ends(self.start(), HALF, reply())
        self.assertIn("has no valid verdict line", self.tools.prompts[-1][1])
        run = self.ends(run, HALF, reply())
        self.assertEqual((run.stands, run.reason, len(self.tools.prompts)), ("stop", "tasks gave no valid verdict.", 2))

    def test_a_transcript_missing_or_unreadable_gives_no_error(self):
        for text in (None, "not json\n{\n"):
            with self.subTest(text=text):
                self.setUp()
                run = self.start()
                if text:
                    (self.folder / "s.jsonl").write_text(text, encoding="utf-8")
                self.assertEqual(self.finish_agent(run, run.agent, "tasks", "VERDICT: READY\n").current["id"], "build")

    def test_evidence_does_not_pass_on_rows_from_before_the_error(self):
        for line, step in ((PASSING, "evidence"), (reply(), "open-pr")):
            with self.subTest(step):
                self.setUp()
                run = self.engine.start("repo", "DE-1", self.root, "main", validate(expand({"steps": ["tasks", "build", "evidence", "open-pr"]}, "x")), self.source)
                run = self.finish_agent(run, run.agent, "tasks", "## Done when\n\n- It saves.\n\nVERDICT: READY\n")
                run = self.finish_agent(run, run.step_agent, "build")
                self.assertEqual(run.current["id"], "evidence", run.reason)
                (self.kept() / "captures" / "a.png").write_bytes(b"png")
                (self.kept() / "app-evidence.md").write_text(ROWS, encoding="utf-8")
                run = self.says(run, line)
                passed = [e["step"] for e in self.engine.store.history() if e["type"] == "step" and e.get("verdict") == "PASS"]
                self.assertEqual((passed, self.ruled()), ([], [("evidence", "API error")]) if step == "evidence" else (["evidence"], []), run.reason)

    def test_a_talk_stays_open_until_a_whole_turn_ends_it(self):
        for error in (PASSING, LASTING):
            with self.subTest(error=error["error"]):
                self.setUp()
                run = self.ends(self.engine.start("repo", "DE-1", self.root, "main", TALK, self.source), WHOLE, error)
                self.assertEqual((run.stands, run.phase, run.your_turn, self.ruled()), ("working", "prompted", True, []), run.reason)
                self.assertEqual(self.tools.closed, [])
                self.assertNotEqual(self.says(run, PERSON, reply()).phase, "prompted")

    def test_a_talk_whose_pane_has_gone_stops_with_the_cut_off(self):
        run = self.ends(self.engine.start("repo", "DE-1", self.root, "main", TALK, self.source), WHOLE, PASSING)
        self.tools.statuses[run.step_agent or run.agent] = "gone"
        run = self.engine.advance(run)
        self.assertEqual((run.stands, run.reason_code, self.ruled()), ("stop", "report", []))
        self.assertIn("talk was cut off by a passing API error with its report begun", run.reason)

    def cut_in_round_two(self, step, report, *lines):
        """Round 1 of this review blocks on F1. Round 2 ends with this report and these lines, its own line notes written."""
        self.setUp()
        self.notes = self.kept() / ("security-notes.json" if step == "security" else "notes.json")
        run = self.engine.start("repo", "DE-1", self.root, "main", validate(expand({"steps": ["build", step]}, "x")), self.source)
        run = self.ends(run, "Done.\n", reply())
        self.notes.write_text('["round 1"]', encoding="utf-8")
        run = self.ends(self.ends(run, BLOCKS, reply()), "Done.\n", reply())
        self.assertEqual((run.stands, run.current["id"]), ("working", step), run.reason)
        self.notes.write_text("[]", encoding="utf-8")
        return self.ends(run, report, *lines)

    def reads_round_one_last(self, run, step, *cut):
        """The new reviewer's prompt and files give round 1 as the last review, and each cut-off report is stale."""
        self.assertEqual((run.stands, run.current["id"], run.phase, run.cut_report), ("working", step, "prompted", ""), run.reason)
        self.assertIn(f"The last review is the highest numbered `{self.kept()}/{step}-*.md`", self.tools.prompts[-1][1])
        self.assertEqual({path.name: path.read_text(encoding="utf-8") for path in self.kept().glob(f"{step}*.md")}, {f"{step}-1.md": BLOCKS})
        self.assertEqual([path.read_text(encoding="utf-8") for path in self.kept().glob(f"{self.notes.stem}*.json")], ['["round 1"]'])
        self.assertEqual([path.read_text(encoding="utf-8") for path in sorted(self.kept().glob(f"stale-*.{step}.md"))], list(cut))
        self.assertEqual((self.kept() / f"stale-1.{self.notes.name}").read_text(encoding="utf-8"), "[]")

    def test_a_review_cut_off_in_round_two_leaves_round_one_as_the_last_review(self):
        for step in ("ai-review", "security"):
            for report in ("## Findings\n", PASSES):
                with self.subTest(step=step, report=report):
                    run = self.later(self.cut_in_round_two(step, report, PASSING))
                    self.reads_round_one_last(run, step, report)
                    run = self.ends(run, "## Findings\n\nHalf again.\n", PASSING)
                    self.assertEqual((run.stands, run.reason_code), ("stop", "report"))
                    run = self.engine.advance(self.engine.retry(run))
                    self.reads_round_one_last(run, step, report, "## Findings\n\nHalf again.\n")
                    self.assertEqual(self.ends(run, PASSES, reply()).stands, "finished", run.reason)

    def test_a_retry_after_an_error_that_wont_pass_leaves_round_one_as_the_last_review(self):
        for step in ("ai-review", "security"):
            with self.subTest(step=step):
                run = self.cut_in_round_two(step, PASSES, LASTING)
                self.assertEqual((run.stands, run.reason_code), ("stop", "report"))
                self.reads_round_one_last(self.engine.advance(self.engine.retry(run)), step, PASSES)

    def test_a_whole_round_after_a_cut_off_one_keeps_its_number(self):
        run = self.later(self.cut_in_round_two("ai-review", PASSES, PASSING))
        run = self.ends(run, BLOCKS.replace("F1", "F2"), reply())
        run = self.ends(self.ends(run, "Done.\n", reply()), "Done.\n", reply())  # a second send-back asks for a design note first
        self.assertEqual(run.current["id"], "ai-review", run.reason)
        self.assertEqual((self.kept() / "ai-review-2.md").read_text(encoding="utf-8"), BLOCKS.replace("F1", "F2"))

    def test_no_step_moves_on_while_its_last_reply_is_an_api_error(self):
        """A rule that always holds, on turns made from a fixed seed, for a step with a verdict and one with none."""
        dice, ends = random.Random(1367), {True: 0, False: 0}
        for case in range(120):
            self.setUp()
            step, after = dice.choice((("tasks", "build"), ("build", "ai-review")))
            run = self.at(step)
            for turn in range(3):
                broken = dice.random() < 0.6
                report = dice.choice((HALF, WHOLE)) if broken else WHOLE
                last = dice.choice((PASSING, LASTING)) if broken else reply()
                run = self.ends(run, report, *dice.choices((reply(), PASSING, LASTING, PERSON), k=dice.randint(0, 4)), last, *[PERSON] * dice.randint(0, 1))
                with self.subTest(case=case, turn=turn, step=step):
                    self.assertEqual(run.current["id"], step if broken else after, run.reason)
                ends[broken] += 1
                if not broken or run.stands != "working":
                    break
                run = self.later(run)
        self.assertGreater(min(ends.values()), 20, ends)

    def test_more_looks_in_the_minute_of_waiting_change_nothing(self):
        """The same result when run twice, on looks made from a fixed seed."""
        dice = random.Random(1367)
        for case in range(40):
            self.setUp()
            step = dice.choice(("tasks", "build"))
            run = self.ends(self.at(step), dice.choice((HALF, WHOLE)), PASSING)
            waiting, until = self.counts(), self.now + 60
            self.assertEqual(waiting[2], [(step, "API error")])
            for at in sorted(dice.uniform(self.now, until - 1) for _ in range(dice.randint(1, 6))):
                self.now = at
                run = self.engine.advance(run)
                with self.subTest(case=case, step=step, at=at):
                    self.assertEqual((run.stands, run.current["id"], self.counts()), ("working", step, waiting))
            self.now = until
            self.engine.advance(run)
            self.assertEqual((len(self.tools.prompts), self.ruled()), (waiting[1] + 1, waiting[2]))


if __name__ == "__main__":
    unittest.main()
