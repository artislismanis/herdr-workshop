"""A prompt herdr says stalled gets one more try in each step of a run, in the same call."""

import isolation  # noqa: F401
import random
import unittest

from fakes import Case, to_draft
from workshop.shell import ToolError

AGENT = "ws-fd420d-de-1"
STALL = 'herdr agent failed: {"error":{"code":"agent_prompt_stalled","message":"no work seen"}}'
DOWN = 'herdr agent failed: {"error":{"code":"server_not_running","message":"no herdr server is running"}}'
HUNG = "herdr agent ran past 600 seconds"
REFUSED = 'herdr agent failed: {"error":{"code":"agent_blocked","message":"the agent waits on a person"}}'
ASK = "Ask: Which way?\nWhy now: It blocks the build.\nOption 1: Left. Short.\nRecommendation: 1, as it is short.\n"
FINDINGS = "## Findings\n\n### F1 blocking: it breaks\n\nx\n\nVERDICT: CHANGES_NEEDED\n"
# What each send does, the words the run stops with and the sends it took.
FAILS = {
    "a second stall": (["stall", "stall"], STALL, 2),
    "no answer to the lookup": (["silent"], STALL, 1),
    "no server at the second try": (["stall", "down"], DOWN, 2),
    "a second try that hangs": (["stall", "hung"], HUNG, 2),
    "a blocked agent": (["blocked", "refused"], REFUSED, 2),
    "an unknown state": (["unknown"], STALL, 1),
}


class Died(BaseException):
    """A tick that dies where this is raised."""


class Stalled(Case):
    def setUp(self):
        super().setUp()
        self.begin()

    def begin(self):
        """Each send takes the next of `plan`, and goes through where it has none."""
        self.plan, self.tried, self.to_busy, self.dying = [], [], [], ""
        real, looks, retrying = self.tools.prompt, self.tools.agent_status, []

        def prompt(name, text):
            if retrying == [(name, text)] and self.tools.statuses[name] == "working":
                self.to_busy.append((name, text))
            retrying.clear()
            self.tried.append((name, text))
            how = self.plan.pop(0) if self.plan else "ok"
            if how == "killed":
                raise Died
            if how in ("ok", "late"):
                real(name, text)
            if how == "ok":
                return
            if how == "silent":
                self.tools.unanswered.add(name)
            if how == "dies":
                self.dying = name
            if how in ("blocked", "unknown", "done", "gone"):
                self.tools.statuses[name] = how
            failed = {"down": DOWN, "hung": HUNG, "refused": REFUSED}.get(how, STALL)
            if failed == STALL:
                retrying.append((name, text))
            raise ToolError(failed)

        def status(name):
            if name == self.dying:
                self.dying = ""
                raise Died
            return looks(name)

        self.tools.prompt, self.tools.agent_status = prompt, status

    def retried(self):
        return [(e["step"], e["rule"]) for e in self.engine.store.history() if e["type"] == "rule_retried"]

    def had(self):
        """All that agents were sent."""
        return "\n".join(text for _, text in self.tools.prompts + self.tools.told)

    def asked(self):
        """A run that waits on a question of its first step."""
        run = self.start()
        self.engine._ask_file(run).write_text(ASK, encoding="utf-8")
        self.tools.statuses[AGENT] = "idle"
        return self.engine.advance(run)

    def reviewed(self):
        """A run whose review is under way, with a note for the next build."""
        run = self.finish_agent(self.start(), AGENT, "tasks", "VERDICT: READY\n")
        run = self.finish_agent(run, run.step_agent, "build")
        run.guidance = [{"text": "Keep the old name.", "read": False, "planned": True}]
        return run

    def free(self, run):
        """herdr answers again, and the agent waits for a prompt."""
        self.tools.unanswered.clear()
        self.tools.statuses[run.step_agent or run.agent] = "idle"

    def test_one_stall_is_tried_again_and_nobody_hears(self):
        for how in ("stall", "done"):
            with self.subTest(how=how):
                self.setUp()
                self.plan = [how]
                run = self.start()
                self.assertEqual((run.stands, run.phase, self.retried()), ("working", "prompted", [("tasks", "prompt stalled")]), run.reason)
                self.assertEqual((self.tried, len(self.tools.prompts), self.tools.started), ([self.tried[0]] * 2, 1, [AGENT]))

    def test_a_second_stall_stops_as_before_and_again_after_a_retry_by_hand(self):
        self.plan = ["stall", "stall"]
        run = self.start()
        stopped = ("stop", "broken", "raw-broken-tool-error", f"tasks failed: {STALL}")
        self.assertEqual((run.stands, run.reason_code, run.reason_word, run.reason), stopped)
        self.plan = ["stall"]
        run = self.engine.retry(run)
        self.assertEqual((run.stands, run.reason_code, run.reason_word, run.reason), stopped)
        self.assertEqual((len(self.tried), len(self.retried())), (3, 1))

    def test_a_later_round_of_the_step_gets_no_more_tries(self):
        run = self.start()
        self.plan = ["stall"]
        run = self.finish_agent(run, AGENT, "tasks", "VERDICT: READY\n")
        self.assertEqual((run.current["id"], run.stands, self.retried()), ("build", "working", [("build", "prompt stalled")]), run.reason)
        run = self.finish_agent(run, run.step_agent, "build")
        self.plan = ["stall"]
        run = self.finish_agent(run, run.step_agent, "ai-review", FINDINGS)
        self.assertEqual((run.stands, run.current["id"], run.reason), ("stop", "build", f"build failed: {STALL}"))

    def test_the_second_prompt_is_the_first_one_findings_and_note_and_all(self):
        run, before = self.reviewed(), len(self.tried)
        self.plan = ["stall"]
        run = self.finish_agent(run, run.step_agent, "ai-review", FINDINGS)
        first, second = self.tried[before:]
        self.assertEqual((first, run.current["id"], run.guidance[0]["read"]), (second, "build", True))
        for held in ("ai-review.md", "Keep the old name."):
            self.assertIn(held, self.tools.prompts[-1][1])

    def test_a_prompt_that_arrives_late_is_not_sent_again(self):
        self.plan = ["late"]
        run = self.start()
        self.assertEqual((run.stands, run.phase, len(self.tried), self.tools.closed, self.tools.started), ("working", "prompted", 1, [], [AGENT]), run.reason)
        self.assertEqual(self.finish_agent(run, AGENT, "tasks", "VERDICT: READY\n").current["id"], "build")

    def test_an_answer_reaches_the_agent_once_and_is_let_go(self):
        for how, tries in (("stall", 2), ("late", 1)):
            with self.subTest(how=how):
                self.setUp()
                run, before = self.asked(), len(self.tried)
                self.plan = [how]
                run = self.engine.answer(run, "Go left.")
                self.assertEqual((run.stands, len(self.tried) - before, "answered" in run.current, self.retried()), ("working", tries, False, [("tasks", "prompt stalled")]), run.reason)
                self.assertEqual(self.had().count("Go left."), 1)

    def test_an_answer_that_did_not_go_stays_and_goes_with_a_retry_by_hand(self):
        for name, (plan, said, tries) in FAILS.items():
            with self.subTest(name):
                self.setUp()
                run, before = self.asked(), len(self.tried)
                self.plan = list(plan)
                run = self.engine.answer(run, "Go left.")
                self.assertEqual((run.stands, len(self.tried) - before, "answered" in run.current), ("stop", tries, True), run.reason)
                self.assertTrue(run.reason.startswith(f"tasks failed: {said}"), run.reason)
                self.free(run)
                run = self.engine.retry(run)
                self.assertEqual((run.stands, "answered" in run.current), ("working", False), run.reason)
                self.assertIn("Go left.", self.tools.prompts[-1][1])

    def test_a_note_that_did_not_go_stays_unread_and_goes_with_a_retry_by_hand(self):
        for name, (plan, said, tries) in FAILS.items():
            with self.subTest(name):
                self.setUp()
                run, before = self.reviewed(), len(self.tried)
                self.plan = list(plan)
                run = self.finish_agent(run, run.step_agent, "ai-review", FINDINGS)
                self.assertEqual((run.stands, run.current["id"], len(self.tried) - before, run.guidance[0]["read"]), ("stop", "build", tries, False), run.reason)
                self.assertTrue(run.reason.startswith(f"build failed: {said}"), run.reason)
                self.free(run)
                run = self.engine.retry(run)
                self.assertEqual((run.stands, run.guidance[0]["read"]), ("working", True), run.reason)
                self.assertIn("Keep the old name.", self.tools.prompts[-1][1])

    def test_an_agent_in_an_unknown_state_is_sent_nothing_and_counts_as_no_retry(self):
        self.plan = ["unknown"]
        run = self.start()
        self.assertEqual((run.stands, len(self.tried), self.retried()), ("stop", 1, []), run.reason)

    def test_a_tick_that_dies_loses_nothing_and_leaves_one_live_agent(self):
        for plan in (["killed"], ["dies"], ["stall", "killed"]):  # in the first try, as on the old code, before the second and in it
            with self.subTest(plan=plan):
                self.setUp()
                run = self.reviewed()
                self.engine.save(run)
                self.plan = list(plan)
                with self.assertRaises(Died):
                    self.finish_agent(run, run.step_agent, "ai-review", FINDINGS)
                self.engine = self.fresh_engine()
                run = self.engine.store.peek("repo", "DE-1")
                self.assertEqual((run.ruled, run.guidance[0]["read"]), ({}, False))
                live, start, close = [run.step_agent], self.tools.start_agent, self.tools.close_pane
                panes = {run.step_pane: run.step_agent}

                def started(name, pane, *rest, **more):
                    panes[pane] = name
                    live.append(name)
                    self.assertLessEqual(len(set(filter(None, live))), 1)
                    return start(name, pane, *rest, **more)

                def closed(pane):
                    if panes.get(pane) in live:
                        live.remove(panes[pane])
                    return close(pane)

                self.tools.start_agent, self.tools.close_pane = started, closed
                run = self.engine.advance(run)
                self.assertEqual((run.stands, run.current["id"], run.guidance[0]["read"]), ("working", "build", True), run.reason)
                for held in ("ai-review.md", "Keep the old name."):
                    self.assertIn(held, self.tools.prompts[-1][1])

    def test_a_second_check_stops_at_once(self):
        run = self.start()
        run.check_of, self.plan, before = "DE-0", ["stall"], len(self.tried)
        with self.assertRaisesRegex(ToolError, "agent_prompt_stalled"):
            self.engine._new_turn(run, AGENT, "Carry on.")
        self.assertEqual((len(self.tried), self.retried()), (before + 1, []))

    def test_the_prompt_that_opens_a_talk_is_tried_again(self):
        pipeline = to_draft()
        pipeline["steps"][0] = pipeline["steps"][0] | {"interactive": True}
        self.plan = ["stall"]
        run = self.engine.start("repo", "DE-1", self.root, "main", pipeline, self.source)
        self.assertEqual((run.stands, run.phase, len(self.tried), len(self.tools.prompts)), ("working", "prompted", 2, 1), run.reason)

    def test_whatever_happens_each_step_has_one_try_and_nothing_unsent_is_let_go(self):
        chosen, met = random.Random(1736), set()
        for case in range(60):
            with self.subTest(case=case):
                self.setUp()
                self.plan = [chosen.choice(["ok", "ok", "stall", "stall", "late", "silent", "down", "unknown", "blocked", "refused"]) for _ in range(16)]
                run, answers = self.start(), []
                for turn in range(12):
                    self.tools.unanswered.clear()
                    if run.stands == "stop":
                        self.free(run)
                        run = self.engine.retry(run)
                    elif run.stands == "wait":
                        answers.append(f"Answer {turn}.")
                        run = self.engine.answer(run, answers[-1])
                    elif run.stands != "working" or not run.current or run.phase != "prompted":
                        run = self.engine.advance(run)
                    elif chosen.random() < 0.4:
                        self.engine._ask_file(run).write_text(ASK, encoding="utf-8")
                        self.free(run)
                        run = self.engine.advance(run)
                    else:
                        if chosen.random() < 0.5:
                            run.guidance.append({"text": f"Note {turn}.", "read": False, "planned": True})
                        step = run.current["id"]
                        run = self.finish_agent(run, run.step_agent or run.agent, step, "VERDICT: READY\n" if step == "tasks" else "VERDICT: PASS\n")
                    kept = (run.current or {}).get("answered", "")
                    self.assertEqual([one for one in answers if one not in kept and one not in self.had()], [])
                    self.assertEqual([one for one in run.guidance if one["read"] and one["text"] not in self.had()], [])
                    met |= {"answer kept"} if kept else set()
                    met |= {"note read"} if any(one["read"] for one in run.guidance) else set()
                steps = [step for step, rule in self.retried() if rule == "prompt stalled"]
                self.assertEqual((len(steps), self.to_busy), (len(set(steps)), []))
                met |= {"retried"} if steps else set()
        self.assertEqual(met, {"answer kept", "note read", "retried"})  # or the cases prove nothing


if __name__ == "__main__":
    unittest.main()
