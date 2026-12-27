"""A `resume` of a stopped talk keeps its agent, also where that agent sits at the usage limit menu."""

import isolation  # noqa: F401
import random
import unittest
from unittest import mock

import test_operator_act_done
from workshop.pipeline import blocks
from workshop.shell import Unanswered

MONDAY = 3 * 86400.0
TALK = "interview-work-item"
SEED, ROUNDS = 1345, 150


class ResumeKeepsATalk(test_operator_act_done.Limited):
    def talk(self):
        """A talk under way, stopped as for a frozen pane."""
        self.setUp()
        pipeline = {"name": "x", "steps": [{"id": TALK, **blocks()[TALK]}]}
        run = self.engine.start("repo", "DE-1", self.root, "main", pipeline, self.source)
        self.assertEqual((run.current["id"], run.phase, run.current["read_only"], run.current["interactive"]), (TALK, "prompted", True, True), run.reason)
        self.engine._stop_run(run, f"Agent {run.step_agent} showed nothing new for 30 minutes.", "broken")
        self.engine.save(run)
        self.before = self.sent()
        self.kept_agent = (run.step_agent, run.step_pane)
        return run

    def at_menu(self, run):
        self.transcript(weekly=self.now + MONDAY)
        self.tools.statuses[run.step_agent] = "blocked"

    def sent(self):
        return len(self.tools.started), len(self.tools.prompts), len(self.tools.told), list(self.tools.closed)

    def kept_alive(self, run):
        self.assertEqual((run.step_agent, run.step_pane), self.kept_agent, run.reason)
        self.assertEqual((len(self.tools.started), self.tools.closed), (self.before[0], self.before[3]), run.reason)

    def untouched(self, run):
        self.kept_alive(run)
        self.assertEqual(self.sent(), self.before, run.reason)

    def test_a_persons_resume_at_the_menu_keeps_the_agent_and_its_pane(self):
        run = self.talk()
        self.at_menu(run)
        run = self.engine.resume(run, person=True)
        self.untouched(run)
        self.assertEqual((run.stands, run.phase, run.your_turn), ("working", "prompted", True), run.reason)

    def test_it_is_kept_where_herdr_gives_no_answer(self):
        run = self.talk()
        self.at_menu(run)
        self.tools.unanswered.add(run.step_agent)
        run = self.engine.resume(run, person=True)
        self.untouched(run)
        self.tools.unanswered.clear()
        run = self.engine.advance(run)
        self.untouched(run)
        self.assertEqual((run.stands, run.your_turn), ("working", True), run.reason)

    def test_an_answer_that_waited_stays_until_the_talk_can_take_it(self):
        for silent in (False, True):
            with self.subTest(silent=silent):
                run = self.talk()
                run.current["answered"] = "Use v2"
                self.at_menu(run)
                if silent:
                    self.tools.unanswered.add(run.step_agent)
                run = self.engine.resume(run, person=True)
                self.untouched(run)
                self.assertEqual((run.stands, run.current["answered"]), ("stop", "Use v2"), run.reason)
                self.tools.unanswered.clear()
                self.tools.statuses[run.step_agent] = "idle"
                run = self.engine.resume(run, person=True) if silent else self.engine.answered_prompt(run)
                self.kept_alive(run)
                self.assertEqual((run.stands, "answered" in run.current), ("working", False), run.reason)
                self.assertEqual(self.tools.prompts[-1], (self.kept_agent[0], "Use v2"))

    def test_a_resume_of_a_review_at_the_menu_still_starts_a_new_agent(self):
        run = self.finish_agent(self.start(), "ws-fd420d-de-1", "tasks", "VERDICT: READY\n")
        run = self.finish_agent(run, run.step_agent, "build", "Done.\n")
        self.assertEqual((run.current["id"], run.phase), ("ai-review", "prompted"), run.reason)
        self.engine._stop_run(run, "It stopped.", "broken")
        self.engine.save(run)
        old = run.step_agent
        self.at_menu(run)
        run = self.engine.resume(run, person=True)
        self.assertEqual((run.stands, run.phase, run.step_agent != old), ("working", "prompted", True), run.reason)

    def test_no_resume_ever_closes_a_live_talk(self):
        rng = random.Random(SEED)
        for n in range(ROUNDS):
            case = {
                "status": rng.choice(("blocked", "blocked", "idle", "done", "working", "unknown")),
                "limited": rng.random() < 0.7,
                "answered": rng.random() < 0.5,
                "person": rng.random() < 0.6,
                "asks": rng.random() < 0.2,
                "changed": rng.random() < 0.3,
                "silent": {look for look in range(6) if rng.random() < 0.3},
            }
            with self.subTest(n=n, **case):
                run = self.talk()
                if case["limited"]:
                    self.transcript(weekly=self.now + MONDAY)
                self.tools.statuses[run.step_agent] = case["status"]
                if case["answered"]:
                    run.current["answered"] = "Use v2"
                if case["asks"]:
                    (self.kept() / "ask.md").write_text("Ask: B?\n", encoding="utf-8")
                if case["changed"]:
                    self.tools.changed = [*self.tools.changed, "?? mine.txt"]
                real, looks = self.tools.agent_status, iter(range(10**6))

                def status(name, silent=case["silent"], real=real, looks=looks):
                    if next(looks) in silent:
                        raise Unanswered("herdr gave no answer")
                    return real(name)

                with mock.patch.object(self.tools, "agent_status", side_effect=status):
                    run = self.engine.resume(run, person=case["person"])
                self.kept_alive(run)
                if case["limited"] and case["status"] == "blocked" and not case["silent"]:
                    self.untouched(run)


if __name__ == "__main__":
    unittest.main()
