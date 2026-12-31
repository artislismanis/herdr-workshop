"""A prompt herdr says stalled gets one more try in each step of a run."""

import isolation  # noqa: F401
import random
import unittest

from fakes import Case, to_draft
from workshop.shell import ToolError, Unanswered

AGENT = "ws-fd420d-de-1"
STALL = 'herdr agent failed: {"error":{"code":"agent_prompt_stalled","message":"no work seen"}}'
DOWN = 'herdr agent failed: {"error":{"code":"server_not_running","message":"no herdr server is running"}}'
ASK = "Ask: Which way?\nWhy now: It blocks the build.\nOption 1: Left. Short.\nRecommendation: 1, as it is short.\n"


class Died(BaseException):
    """A tick that dies where this is raised."""


class Stalled(Case):
    def setUp(self):
        super().setUp()
        self.begin()

    def begin(self):
        """Each send takes the next of `plan`, and goes through where it has none."""
        self.plan, self.tried, self.came_late, self.sent_twice = [], [], set(), []
        real = self.tools.prompt

        def prompt(name, text):
            self.tried.append((name, text))
            if (name, text) in self.came_late and self.tools.statuses[name] == "working":
                self.sent_twice.append((name, text))
            how = self.plan.pop(0) if self.plan else "ok"
            if how == "ok":
                return real(name, text)
            if how == "late":
                self.tools.statuses[name] = "working"
                self.came_late.add((name, text))
            if how == "silent":
                self.tools.unanswered.add(name)
            if how == "dies":
                self.dying = name
            if how == "killed":
                raise Died
            if how == "unanswered":
                raise Unanswered("Can't tell")
            if how in ("unsure", "blocked"):
                self.tools.statuses[name] = {"unsure": "unknown"}.get(how, how)
            raise ToolError({"down": DOWN, "hung": "herdr agent ran past 600 seconds"}.get(how, STALL))

        self.tools.prompt = prompt
        looks, self.dying = self.tools.agent_status, ""

        def status(name):
            if name == self.dying:
                self.dying = ""
                raise Died
            return looks(name)

        self.tools.agent_status = status

    def retried(self):
        return [(e["step"], e["rule"]) for e in self.engine.store.history() if e["type"] == "rule_retried"]

    def test_one_stall_is_tried_again_and_nobody_hears(self):
        self.plan = ["stall"]
        run = self.start()
        self.assertEqual((run.stands, run.phase, run.prompt_owed, self.retried()), ("working", "prompted", [], [("tasks", "prompt stalled")]), run.reason)
        self.assertEqual((len(self.tried), self.tried[0], len(self.tools.prompts)), (2, self.tried[1], 1))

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
        run = self.finish_agent(self.start(), AGENT, "tasks", "VERDICT: READY\n")
        self.assertEqual((run.current["id"], self.retried()), ("build", []))
        run.ruled["build:prompt stalled"] = 1  # as after a stall in its first round
        self.engine.save(run)
        run = self.finish_agent(run, run.step_agent, "build")
        self.plan = ["stall"]
        run = self.finish_agent(run, run.step_agent, "ai-review", "## Findings\n\n### F1 blocking: it breaks\n\nx\n\nVERDICT: CHANGES_NEEDED\n")
        self.assertEqual((run.stands, run.current["id"], run.reason), ("stop", "build", f"build failed: {STALL}"))

    def test_the_second_prompt_is_the_first_one_findings_and_all(self):
        run = self.finish_agent(self.start(), AGENT, "tasks", "VERDICT: READY\n")
        run = self.finish_agent(run, run.step_agent, "build")
        self.plan, before = ["stall"], len(self.tried)
        run = self.finish_agent(run, run.step_agent, "ai-review", "## Findings\n\n### F1 blocking: it breaks\n\nx\n\nVERDICT: CHANGES_NEEDED\n")
        first, second = self.tried[before:]
        self.assertEqual((first, run.current["id"]), (second, "build"))
        self.assertIn("ai-review.md", self.tools.prompts[-1][1])

    def test_a_prompt_that_lands_late_is_not_sent_again(self):
        self.plan = ["late"]
        run = self.start()
        self.assertEqual((run.stands, run.phase, run.prompt_owed, len(self.tried), self.tools.closed, self.tools.started), ("working", "prompted", [], 1, [], [AGENT]))
        self.assertEqual(self.finish_agent(run, AGENT, "tasks", "VERDICT: READY\n").current["id"], "build")

    def test_no_answer_from_herdr_leaves_it_for_the_next_tick(self):
        self.plan = ["silent"]
        run = self.start()
        run = self.engine.advance(run)
        self.assertEqual((run.stands, len(self.tried), len(run.prompt_owed)), ("working", 1, 4), run.reason)
        self.tools.unanswered.clear()
        self.now += 3600
        run = self.engine.advance(run)
        self.assertEqual((run.stands, run.prompt_owed, len(self.tried), run.started_at, self.tools.started), ("working", [], 2, self.now, [AGENT]), run.reason)

    def test_no_answer_to_the_second_try_itself_is_no_second_stall_and_ends_the_tick(self):
        for how in ("unanswered", "down", "hung"):
            for after, stands in (("ok", "working"), ("stall", "stop")):
                with self.subTest(how=how, after=after):
                    self.setUp()
                    self.plan = ["stall", how, how, after]
                    run = self.start()
                    for tries in (2, 3):
                        self.assertEqual((run.stands, run.phase, len(self.tried), len(self.retried())), ("working", "prompted", tries, 1), run.reason)
                        run = self.engine.advance(run)
                    self.assertEqual((run.stands, len(self.tried), self.tools.started), (stands, 4, [AGENT]), run.reason)

    def test_an_answer_whose_second_try_gets_none_waits_for_the_next_tick(self):
        run = self.start()
        self.engine._ask_file(run).write_text(ASK, encoding="utf-8")
        self.tools.statuses[AGENT] = "idle"
        run = self.engine.advance(run)
        self.plan, before = ["stall", "down"], len(self.tried)
        run = self.engine.answer(run, "Go left.")
        self.assertEqual((run.stands, len(self.tried) - before), ("working", 2), run.reason)
        run = self.engine.advance(run)
        self.assertEqual((run.stands, len(self.tried) - before, run.prompt_owed), ("working", 3, []), run.reason)
        self.assertIn("Go left.", self.tools.prompts[-1][1])

    def test_an_agent_herdr_cannot_tell_the_state_of_is_asked_after_again(self):
        for later, tries in (("idle", 2), ("working", 1)):
            with self.subTest(later=later):
                self.setUp()
                self.plan = ["unsure"]
                run = self.engine.advance(self.start())
                self.assertEqual((run.stands, len(self.tried), len(run.prompt_owed)), ("working", 1, 4), run.reason)
                self.tools.statuses[AGENT] = later
                run = self.engine.advance(run)
                self.assertEqual((run.stands, len(self.tried), run.prompt_owed), ("working", tries, []), run.reason)

    def test_an_agent_whose_state_stays_unknown_meets_the_deadline(self):
        self.plan = ["unsure"]
        run = self.engine.advance(self.start())
        self.now += 24 * 3600
        run = self.engine.advance(run)
        self.assertEqual((run.stands, run.reason_word, len(self.tried)), ("stop", "deadline", 1), run.reason)

    def test_a_late_first_try_that_has_finished_is_not_sent_again(self):
        self.plan = ["unsure"]
        run = self.finish_agent(self.start(), AGENT, "tasks", "VERDICT: READY\n")
        self.assertEqual((run.current["id"], self.tried.count(self.tried[0])), ("build", 1), run.reason)

    def test_a_later_message_takes_the_place_of_one_still_owed(self):
        self.plan = ["silent"]
        run = self.start()
        self.tools.unanswered.clear()
        self.engine._new_turn(run, AGENT, "Carry on.")
        self.assertEqual((run.prompt_owed, self.tried[-1]), ([], (AGENT, "Carry on.")))

    def test_a_tick_that_dies_leaves_one_try_at_the_same_agent(self):
        for plan in (["dies"], ["stall", "killed"]):  # before the second try, and in it
            with self.subTest(plan=plan):
                self.setUp()
                before = len(plan)
                self.plan = plan
                with self.assertRaises(Died):
                    self.start()
                self.engine = self.fresh_engine()
                self.plan = ["stall"]
                run = self.engine.advance(self.engine.store.peek("repo", "DE-1"))
                run = self.engine.advance(run)
                self.assertEqual((run.stands, run.reason, len(self.tried), self.tools.started), ("stop", f"tasks failed: {STALL}", before + 1, [AGENT]))

    def test_a_second_check_stops_at_once(self):
        run = self.start()
        run.check_of, self.plan, before = "DE-0", ["stall"], len(self.tried)
        with self.assertRaisesRegex(ToolError, "agent_prompt_stalled"):
            self.engine._new_turn(run, AGENT, "Carry on.")
        self.assertEqual((len(self.tried), self.retried()), (before + 1, []))

    def test_an_answer_that_stalls_reaches_the_agent(self):
        run = self.start()
        self.engine._ask_file(run).write_text(ASK, encoding="utf-8")
        self.tools.statuses[AGENT] = "idle"
        run = self.engine.advance(run)
        self.assertEqual(run.stands, "wait", run.reason)
        self.plan, before = ["stall"], len(self.tried)
        run = self.engine.answer(run, "Go left.")
        self.assertEqual((run.stands, len(self.tried) - before, self.retried()), ("working", 2, [("tasks", "prompt stalled")]), run.reason)
        self.assertIn("Go left.", self.tools.prompts[-1][1])
        self.assertNotIn("answered", run.current)

    def answered(self, *plan):
        """A run whose question you answered with these sends."""
        self.setUp()
        run = self.start()
        self.engine._ask_file(run).write_text(ASK, encoding="utf-8")
        self.tools.statuses[AGENT] = "idle"
        run = self.engine.advance(run)
        self.plan = list(plan)
        return self.engine.answer(run, "Go left.")

    def test_an_answer_outlives_a_second_try_that_fails_and_goes_with_a_retry_by_hand(self):
        for new_agent in (False, True):
            with self.subTest(new_agent=new_agent):
                run = self.answered("stall", "down", "stall")
                self.assertEqual((run.stands, "answered" in run.current), ("working", True), run.reason)
                run = self.engine.advance(run)
                self.assertEqual((run.stands, run.reason), ("stop", f"tasks failed: {STALL}"))
                if new_agent:
                    self.tools.statuses[AGENT] = "gone"
                run = self.engine.retry(run)
                self.assertEqual((run.stands, "answered" in run.current), ("working", False), run.reason)
                self.assertIn("Go left.", self.tools.prompts[-1][1])

    def test_an_answer_waits_while_its_agent_is_blocked_and_then_goes(self):
        run = self.answered("blocked")
        run = self.engine.advance(run)
        self.assertEqual((run.stands, len(run.prompt_owed), "answered" in run.current), ("working", 4, True), run.reason)
        before = len(self.tried)
        self.tools.statuses[AGENT] = "idle"
        run = self.engine.advance(run)
        self.assertEqual((run.stands, len(self.tried) - before, run.prompt_owed, "answered" in run.current), ("working", 1, [], False), run.reason)
        self.assertIn("Go left.", self.tools.prompts[-1][1])

    def test_an_answer_an_agent_blocked_too_long_never_had_goes_with_a_retry_by_hand(self):
        run = self.answered("blocked")
        run = self.engine.advance(run)
        self.now += 3600
        run = self.engine.advance(run)
        self.assertEqual((run.stands, run.reason_word, "answered" in run.current), ("stop", "waiting", True), run.reason)
        self.tools.statuses[AGENT] = "idle"
        run = self.engine.retry(run)
        self.assertEqual((run.stands, "answered" in run.current), ("working", False), run.reason)
        self.assertIn("Go left.", self.tools.prompts[-1][1])

    def test_an_answer_that_arrived_late_is_let_go_and_sent_once(self):
        for how in ("late", "blocked"):
            with self.subTest(how=how):
                run = self.answered(how)
                before = len(self.tried)
                self.tools.statuses[AGENT] = "working"
                run = self.engine.advance(run)
                self.assertEqual((run.stands, len(self.tried), run.prompt_owed, "answered" in run.current), ("working", before, [], False), run.reason)

    def test_an_answer_in_the_prompt_of_the_step_is_kept_until_that_prompt_goes(self):
        for how, after in (("down", "stall"), ("blocked", "stall"), ("down", "ok")):
            with self.subTest(how=how, after=after):
                run = self.answered("stall", "stall")
                self.assertEqual(run.stands, "stop", run.reason)
                run.ruled = {}
                self.plan = ["blocked", after] if how == "blocked" else ["stall", how, after]
                run = self.engine.retry(run)
                self.assertEqual((run.stands, "answered" in run.current), ("working", True), run.reason)
                self.tools.statuses[AGENT] = "idle"
                run = self.engine.advance(run)
                self.assertEqual((run.stands, "answered" in run.current), ("stop", True) if after == "stall" else ("working", False), run.reason)
                if after == "stall":
                    run = self.engine.retry(run)
                self.assertIn("Go left.", self.tools.prompts[-1][1])

    def test_a_note_in_a_prompt_that_never_went_is_in_the_next_one(self):
        run = self.finish_agent(self.start(), AGENT, "tasks", "VERDICT: READY\n")
        run = self.finish_agent(run, run.step_agent, "build")
        run.guidance = [{"text": "Keep the old name.", "read": False, "planned": True}]
        self.plan = ["stall", "down", "stall"]
        run = self.finish_agent(run, run.step_agent, "ai-review", "## Findings\n\n### F1 blocking: it breaks\n\nx\n\nVERDICT: CHANGES_NEEDED\n")
        self.assertEqual((run.current["id"], run.guidance[0]["read"]), ("build", False), run.reason)
        run = self.engine.advance(run)
        self.assertEqual((run.stands, run.guidance[0]["read"]), ("stop", False), run.reason)
        run = self.engine.retry(run)
        self.assertEqual((run.stands, run.guidance[0]["read"]), ("working", True), run.reason)
        self.assertIn("Keep the old name.", self.tools.prompts[-1][1])

    def test_your_note_never_takes_the_place_of_a_step_prompt_still_owed(self):
        self.plan = ["blocked"]
        run = self.engine.advance(self.start())
        self.now += 3600
        run = self.engine.advance(run)
        self.assertEqual((run.stands, run.reason_word), ("stop", "waiting"), run.reason)
        self.tools.statuses[AGENT] = "idle"
        run = self.engine.retry(run, "Go right.")
        said = self.tools.prompts[-1][1]
        self.assertEqual((run.stands, "Go right." in said, "and follow it." in said), ("working", True, True), said)

    def test_the_prompt_that_opens_a_talk_is_tried_again(self):
        pipeline = to_draft()
        pipeline["steps"][0] = pipeline["steps"][0] | {"interactive": True}
        self.plan = ["stall"]
        run = self.engine.start("repo", "DE-1", self.root, "main", pipeline, self.source)
        self.assertEqual((run.stands, run.phase, len(self.tried), len(self.tools.prompts)), ("working", "prompted", 2, 1), run.reason)

    def test_whatever_happens_each_step_has_one_try_and_no_agent_at_work_hears_twice(self):
        chosen = random.Random(1736)
        for case in range(60):
            with self.subTest(case=case):
                self.setUp()
                self.plan = [chosen.choice(["ok", "ok", "stall", "stall", "late", "silent", "down", "unsure", "blocked"]) for _ in range(12)]
                run = self.start()
                for _ in range(10):
                    self.tools.unanswered.clear()
                    if run.stands == "stop":
                        run = self.engine.retry(run)
                    elif run.stands == "working" and run.current and run.phase == "prompted" and not run.prompt_owed and chosen.random() < 0.6:
                        step = run.current["id"]
                        run = self.finish_agent(run, run.step_agent or run.agent, step, "VERDICT: READY\n" if step == "tasks" else "VERDICT: PASS\n")
                    else:
                        run = self.engine.advance(run)
                steps = [step for step, rule in self.retried() if rule == "prompt stalled"]
                self.assertEqual((len(steps), self.sent_twice), (len(set(steps)), []))


if __name__ == "__main__":
    unittest.main()
