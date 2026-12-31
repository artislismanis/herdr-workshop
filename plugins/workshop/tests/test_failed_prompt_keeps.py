"""What a step's prompt carries, across a failed send, a retry and a pass by hand."""

import isolation  # noqa: F401
import random
import unittest
from unittest import mock

from fakes import Case
from test_findings_after_failed_prompt import DOWN, FINDINGS
from workshop.shell import ToolError, Unanswered

CHANGED = "changed since you last read it"
EARLIER = "This step ran before, in another session"


class Keeps(Case):
    def fail_send(self, step, error=None):
        """Every send of this step's prompt fails until the mock is stopped."""
        send = self.tools.prompt

        def fails(agent, text):
            if f"prompt-{step}-" in text:
                raise error or ToolError(DOWN)
            send(agent, text)

        return mock.patch.object(self.tools, "prompt", side_effect=fails)

    def stopped_at_build(self):
        """`build` sent back by `ai-review`, and its prompt fails."""
        run = self.to_verify()
        with self.fail_send("build"):
            run = self.finish_agent(run, run.step_agent, "ai-review", FINDINGS)
        self.assertEqual((run.stands, run.current["id"]), ("stop", "build"), run.reason)
        return run

    def test_a_retry_still_says_the_work_item_changed(self):
        run = self.to_verify()
        run.work_item_changed = True
        self.engine.save(run)
        with self.fail_send("build"):
            run = self.finish_agent(run, run.step_agent, "ai-review", FINDINGS)
        run = self.engine.retry(run)
        self.assertIn(CHANGED, self.tools.prompts[-1][1])
        self.assertFalse(run.work_item_changed)

    def test_a_retry_points_a_fresh_agent_at_the_last_report(self):
        run = self.engine.retry(self.stopped_at_build())
        self.assertEqual(run.stands, "working", run.reason)
        self.assertIn(EARLIER, self.tools.prompts[-1][1])
        self.assertIn("build-1.md", self.tools.prompts[-1][1])

    def test_a_pass_by_hand_leaves_no_findings_or_sender(self):
        run = self.engine.accept(self.stopped_at_build())
        self.assertEqual((run.current["id"], run.stands), ("ai-review", "working"), run.reason)
        self.assertEqual(run.prompted_with[:2], ["", ""])  # what the next agent step was prompted with

    def test_a_read_only_send_with_no_answer_leaves_nothing_for_later(self):
        run = self.start()
        self.tools.statuses[run.agent] = "idle"
        run.phase, run.next_prompt, run.sender = "", "revise.md", "tasks"
        self.engine.save(run)
        with self.fail_send("tasks", Unanswered("no answer")):
            run = self.engine.advance(run)
        self.assertEqual((run.phase, run.next_prompt, run.sender), ("prompted", "", ""), run.reason)
        run = self.finish_agent(run, run.agent, "tasks", "VERDICT: READY\n")
        self.assertEqual((run.current["id"], run.next_prompt, run.sender), ("build", "", ""), run.reason)

    def test_a_fresh_agent_that_never_starts_keeps_the_report_and_the_line(self):
        run = self.to_verify()
        run = self.finish_agent(run, run.step_agent, "ai-review", FINDINGS)
        run.work_item_changed = True
        self.engine.save(run)
        self.tools.start_fails = True
        run = self.finish_agent(run, run.step_agent or run.agent, "build", "Done.\n")
        self.assertEqual((run.stands, run.current["id"]), ("stop", "ai-review"), run.reason)
        self.assertTrue((self.kept() / "ai-review.md").exists())
        self.assertTrue(run.work_item_changed)

    def test_a_half_review_is_never_put_back(self):
        run = self.to_verify()
        with mock.patch.object(self.tools, "api_error", return_value=("API Error: Overloaded", True)):
            run = self.finish_agent(run, run.step_agent, "ai-review", FINDINGS)
        self.assertEqual(run.cut_report, "ai-review", run.reason)
        self.now += 61
        with self.fail_send("ai-review"):
            run = self.engine.advance(run)
        self.assertEqual((run.stands, run.current["id"]), ("stop", "ai-review"), run.reason)
        self.assertEqual([path.name for path in self.kept().glob("*ai-review*.md") if FINDINGS in path.read_text(encoding="utf-8")], ["stale-1.ai-review.md"])


class Rules(Case):
    """The two rules of the change, each on generated inputs."""

    def inputs(self, count):
        picks = random.Random(1806)
        for number in range(count):
            yield number, {
                "next_prompt": picks.choice(["", "fix.md", "revise.md"]),
                "sender": picks.choice(["", "ai-review"]),
                "work_item_changed": picks.choice([True, False]),
                "earlier": picks.choice([True, False]),
                "cut": picks.choice([True, False]),
                "error": picks.choice([ToolError(DOWN), Unanswered("no answer"), OSError("disk")]),
                "then": picks.choice(["retry", "accept"]),
            }

    def at_build(self, case):
        """`build` about to be prompted, carrying what `case` says."""
        run = self.to_verify()
        run = self.finish_agent(run, run.step_agent, "ai-review", FINDINGS)
        run.phase = ""
        run.next_prompt, run.sender, run.work_item_changed = case["next_prompt"], case["sender"], case["work_item_changed"]
        report = self.kept() / "build.md"
        for old in report.parent.glob("build*.md"):
            old.unlink()
        if case["earlier"]:
            report.write_text("The round before.\n", encoding="utf-8")
            run.cut_report = "build" if case["cut"] else ""
        self.tools.statuses[run.agent] = "idle"
        return run, report

    def lose(self, run, error):
        with mock.patch.object(self.tools, "prompt", side_effect=error), self.assertRaises(type(error)):
            self.engine._prompt_agent(run, run.current)

    def test_a_prompt_that_did_not_arrive_keeps_all_it_carried(self):
        for number, case in self.inputs(12):
            with self.subTest(number=number, case=case):
                self.setUp()
                run, report = self.at_build(case)
                self.lose(run, case["error"])
                self.assertEqual((run.next_prompt, run.sender, run.work_item_changed), (case["next_prompt"], case["sender"], case["work_item_changed"]))
                self.assertEqual(report.read_text(encoding="utf-8") if report.exists() else None, "The round before.\n" if case["earlier"] else None)

    def test_no_later_step_gets_the_prompt_of_a_step_that_is_done(self):
        for number, case in self.inputs(12):
            with self.subTest(number=number, case=case):
                self.setUp()
                run, _ = self.at_build(case)
                if case["then"] == "accept":
                    self.lose(run, ToolError(DOWN))
                    run.stands = "stop"
                    run = self.engine.accept(run)
                    self.assertEqual(run.prompted_with[:2], ["", ""], run.reason)
                else:
                    self.engine._prompt_agent(run, run.current)
                self.assertEqual((run.next_prompt, run.sender), ("", ""), run.reason)


if __name__ == "__main__":
    unittest.main()
