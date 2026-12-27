"""A step with no verdict, broken off by an API error with its report begun, runs again once or stops. It never counts as done."""

import isolation  # noqa: F401
import json
import random
import time
import unittest

import test_operator_act_done
from fakes import to_draft

HALF = "## What changed\n\nHalf of it.\n"
BEGUN = "with its report begun, so build.md can be half done: "


class BrokenOff(test_operator_act_done.Limited):
    def building(self, pipeline=None):
        run = self.engine.start("repo", "DE-1", self.root, "main", pipeline or to_draft(), self.source)
        run = self.finish_agent(run, "ws-fd420d-de-1", "tasks", "VERDICT: READY\n")
        self.assertEqual(run.current["id"], "build", run.reason)
        self.half(run)
        return run

    def half(self, run):
        (self.kept() / "build.md").write_text(HALF, encoding="utf-8")
        self.idle(run)

    def says(self, *lines):
        """The transcript from now on: each line a second after the one before."""
        stamped = [line | {"timestamp": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(self.now + n))} for n, line in enumerate(lines, 1)]
        (self.folder / f"s{int(self.now)}.jsonl").write_text("\n".join(map(json.dumps, stamped)), encoding="utf-8")
        self.now += len(lines) + 1

    def reply(self, text="Done.", **more):
        return {"type": "assistant", "message": {"id": "m", "content": [{"type": "text", "text": text}]}} | more

    def passing(self, text="API Error: Overloaded"):
        return self.reply(text, error="server_error", isApiErrorMessage=True)

    def lasting(self):
        return self.reply("API Error: 401 login", error="authentication_failed", isApiErrorMessage=True, apiErrorStatus=401)

    def ruled(self):
        return [(e["step"], e["rule"]) for e in self.engine.store.history() if e["type"] == "rule_retried"]

    def counts(self, run):
        return len(self.tools.started), len(self.tools.prompts), self.ruled(), dict(run.ruled)

    def test_it_starts_again_after_a_minute_from_the_half_report(self):
        run = self.building()
        first, before = run.step_agent, len(self.tools.prompts)
        self.says(self.reply(), self.passing())
        run = self.engine.advance(run)
        waiting = self.counts(run)
        self.assertEqual((run.stands, run.current["id"], run.wake_at, waiting[1:3]), ("working", "build", self.now + 60, (before, [("build", "API error")])), run.reason)
        for _ in range(3):
            self.now += 15
            run = self.engine.advance(run)
            self.assertEqual((run.current["id"], self.counts(run)), ("build", waiting))
        self.now += 15
        run = self.engine.advance(run)
        self.assertEqual((run.phase, len(self.tools.prompts), self.ruled()), ("prompted", before + 1, [("build", "API error")]))
        self.assertNotEqual(run.step_agent, first)
        self.assertEqual((self.kept() / "build-1.md").read_text(encoding="utf-8"), HALF)
        self.assertIn(str(self.kept() / "build-1.md"), self.tools.prompts[-1][1])
        self.half(run)
        self.says(self.reply())
        self.assertEqual(self.engine.advance(run).current["id"], "ai-review")

    def test_a_second_passing_error_stops(self):
        run = self.building()
        self.says(self.passing())
        run = self.engine.advance(run)
        self.now += 60
        run = self.engine.advance(run)
        starts = len(self.tools.started)
        self.half(run)
        self.says(self.passing("API Error: 529 again"))
        run = self.engine.advance(run)
        self.assertEqual((run.stands, run.current["id"], run.reason_code, run.reason), ("stop", "build", "report", f"build was cut off by a passing API error {BEGUN}API Error: 529 again"))
        self.assertEqual((len(self.tools.started), len(self.ruled())), (starts, 1))

    def test_an_error_that_wont_pass_stops_at_once(self):
        run = self.building()
        self.says(self.lasting())
        run = self.engine.advance(run)
        self.assertEqual((run.stands, run.current["id"], run.reason_code, run.reason, self.ruled()), ("stop", "build", "report", f"build was cut off by an API error {BEGUN}API Error: 401 login", []))

    def test_its_agent_is_not_told_of_a_missing_table(self):
        for error in (self.passing(), self.lasting(), None):
            with self.subTest(error=error and error["error"]):
                self.setUp()
                run = self.building(to_draft("proof"))
                before = len(self.tools.prompts)
                self.says(error or self.reply())
                self.engine.advance(run)
                self.assertEqual(len(self.tools.prompts) - before, 0 if error else 1)  # with no error it is told, so this pipeline does ask

    def test_a_later_turn_of_its_own_counts(self):
        for error in (self.passing(), self.lasting()):
            with self.subTest(error=error["error"]):
                self.setUp()
                run = self.building()
                self.says(error)
                self.says(self.reply())
                run = self.engine.advance(run)
                self.assertEqual((run.current["id"], self.ruled()), ("ai-review", []), run.reason)

    def test_a_question_comes_first(self):
        run = self.building()
        (self.kept() / "ask.md").write_text("Ask: Which one?\nWhy now: It matters.\nOption 1: Yes. Fine.\nRecommendation: 1, as it is fine.\n", encoding="utf-8")
        self.says(self.passing())
        run = self.engine.advance(run)
        self.assertEqual((run.stands, run.reason.split("\n")[0], self.ruled()), ("wait", "build asks: Ask: Which one?", []))

    def test_a_read_only_step_has_its_changes_looked_at_first(self):
        for left in ("commit", "edit"):
            with self.subTest(left):
                self.setUp()
                pipeline = to_draft()
                next(step for step in pipeline["steps"] if step["id"] == "build")["read_only"] = True
                run = self.building(pipeline)
                if left == "commit":
                    self.tools.heads[0] = "c0mm1t"
                else:
                    self.tools.changed = [" M a.py"]
                self.says(self.passing())
                run = self.engine.advance(run)
                if left == "commit":
                    self.assertEqual((run.stands, run.reason_code, self.ruled()), ("stop", "rule", []), run.reason)
                    self.assertIn("build is read-only but changed files. A passing API error cut it off", run.reason)
                else:
                    self.assertEqual((run.stands, run.current["id"], self.tools.changed, self.ruled()), ("working", "build", [], [("build", "API error")]), run.reason)

    def test_a_transcript_missing_or_unreadable_gives_no_error(self):
        for text in (None, "not json\n{\n"):
            with self.subTest(text=text):
                self.setUp()
                run = self.building()
                if text:
                    (self.folder / "s.jsonl").write_text(text, encoding="utf-8")
                self.assertEqual(self.engine.advance(run).current["id"], "ai-review")

    def test_no_turn_that_ends_on_an_api_error_gets_past_the_step(self):
        """A rule that always holds, on turns made from a fixed seed: only a turn whose last reply is the agent's own gets past the step."""
        dice, ends = random.Random(1337), {True: 0, False: 0}
        lines = (self.reply, self.passing, self.lasting, lambda: {"type": "user", "message": {"content": "Go on."}})
        for case in range(100):
            self.setUp()
            run = self.building()
            for turn in range(3):
                broken = dice.random() < 0.6
                self.says(*(dice.choice(lines)() for _ in range(dice.randint(0, 4))), dice.choice((self.passing, self.lasting))() if broken else self.reply(), *[lines[3]()] * dice.randint(0, 1))
                run = self.engine.advance(run)
                first = self.counts(run)
                for _ in range(dice.randint(0, 2)):  # more looks within the minute's wait
                    self.now += dice.randint(0, 29)
                    run = self.engine.advance(run)
                    if broken:
                        with self.subTest(case=case, turn=turn, now=self.now):
                            self.assertEqual(self.counts(run), first)
                with self.subTest(case=case, turn=turn):
                    self.assertEqual(run.current["id"], "build" if broken else "ai-review", run.reason)
                ends[broken] += 1
                if not broken or run.stands != "working":
                    break
                self.now += 60
                run = self.engine.advance(run)
                self.half(run)
        self.assertGreater(min(ends.values()), 20, ends)


if __name__ == "__main__":
    unittest.main()
