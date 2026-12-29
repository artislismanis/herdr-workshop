"""The stop for spend of a `rethink`, and your go after it: docs/reference/cost-and-trust.md, Cost."""

import isolation  # noqa: F401
import random
import unittest

from fakes import acted
from test_note import PLAIN, Noted
from test_operator_act_done import Limited
from workshop.engine_base import RETRY_AFTER

NOTE = "Plan it smaller."


class Priced:
    def price(self, usd):
        spent = self.tools.spent
        self.tools.spent = lambda *window: {**spent(*window), "usd": usd}


class RethinkGo(Priced, Noted):
    def building(self, price=45.0, budget=20):
        """A run at work on its build, with `price` spent on `tasks` and as much again on the build so far."""
        self.price(price)
        self.engine.budget_for = lambda run: 0
        self.to_build(PLAIN)
        self.engine.budget_for = lambda run: budget
        return self.load()

    def rethink(self, run):
        prompted = len(self.tools.prompts)
        run = self.engine.rethink(run, NOTE)
        return run, len(self.tools.prompts) - prompted

    def assert_planning(self, run):
        self.assertEqual((run.stands, run.current["id"], run.over_budget), ("working", "tasks", False), run.reason)
        self.assertIn("prompt-tasks-", self.tools.prompts[-1][1])
        self.assertIn("feedback.md", self.tools.prompts[-1][1])
        self.assertIn(NOTE, self.file("feedback.md"))

    def goes_on_after(self, go):
        run, sent = self.rethink(self.building())
        self.assertEqual((run.stands, run.current["id"], run.over_budget, sent), ("wait", "tasks", True, 0), run.reason)
        self.assertRegex(run.reason, r"\AIt has spent \$90\.00, at least twice its first budget of \$20\.00\. .* Steps left: tasks, build, ")
        self.assertTrue((self.engine.store.files(run) / "stale-1.tasks.md").exists())
        run = go(run)
        self.assert_planning(run)
        run = self.finish_agent(run, run.step_agent or run.agent, "tasks", "VERDICT: READY\n")
        self.assertEqual((run.stands, run.current["id"], run.over_budget), ("working", "build", False), run.reason)

    def test_a_rethink_counts_the_build_it_ends_and_stops_on_that_spend(self):
        run, sent = self.rethink(self.building(price=30.0))
        counted = [event["step"] for event in self.engine.store.events(run) if event["type"] == "spent"]
        self.assertEqual((counted, run.over_budget, sent), (["tasks", "build"], True, 0), run.reason)

    def test_your_carry_on_plans_again_and_no_second_stop_follows(self):
        self.goes_on_after(self.engine.accept)

    def test_your_run_the_step_again_plans_again_and_builds_nothing_old(self):
        self.goes_on_after(self.engine.retry)

    def test_under_twice_the_budget_it_goes_straight_to_tasks(self):
        run, sent = self.rethink(self.building(price=19.99))
        self.assertEqual(sent, 1)
        self.assert_planning(run)

    def test_with_budget_stop_off_it_goes_on_to_tasks(self):
        self.engine.budget_stops = lambda run: False
        run, sent = self.rethink(self.building())
        self.assertEqual(sent, 1)
        self.assert_planning(run)

    def test_no_rethink_prompts_an_agent_on_a_run_that_owes_its_stop(self):
        pick = random.Random(1642)
        for round_ in range(60):
            price, budget = pick.choice([1.0, 9.99, 10.0, 19.99, 20.0, 45.0]), pick.choice([0, 10, 20, 50])
            stops, had_one = pick.random() < 0.7, pick.random() < 0.3
            with self.subTest(round=round_, price=price, budget=budget, stops=stops, had_one=had_one):
                self.setUp()
                self.engine.budget_stops = lambda run, stops=stops: stops
                run = self.building(price, budget)
                run.spend_stopped = had_one
                self.engine.save(run)
                run, sent = self.rethink(run)
                owed = bool(budget) and 2 * price >= 2 * budget and stops and not had_one
                self.assertEqual((sent, run.over_budget, run.spend_stopped), (0 if owed else 1, owed, had_one or owed), run.reason)
                self.assertEqual(acted(self.engine), [("rethink", "build")])


class UsageHold(Priced, Limited):
    def test_a_rethink_while_the_build_waits_out_a_usage_limit_stops_for_spend(self):
        self.price(45.0)
        run = self.finish_agent(self.start(), "ws-fd420d-de-1", "tasks", "VERDICT: READY\n")
        self.transcript(weekly=self.now + 86400)
        self.idle(run)
        run = self.engine.advance(run)
        self.assertEqual((run.current["id"], run.resumes_at), ("build", self.now + 86400 + RETRY_AFTER), run.reason)
        self.engine.budget_for = lambda run: 20
        prompted = len(self.tools.prompts)
        run = self.engine.rethink(run)
        self.assertEqual((run.stands, run.over_budget, run.resumes_at, len(self.tools.prompts)), ("wait", True, 0.0, prompted), run.reason)


if __name__ == "__main__":
    unittest.main()
