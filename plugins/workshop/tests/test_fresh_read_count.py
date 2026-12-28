"""Each check or review that sends work back counts once, with and without its round cap reached: features/fresh_read.md."""

import isolation  # noqa: F401
import copy
import unittest

import test_second_check
from test_fresh_read import Reading
from workshop.engine import Stop
from workshop.features import fresh_read, second_check
from workshop.pipeline import blocks

SENDERS = [(name, verdict) for name, block in blocks().items() for verdict, rule in block.get("then", {}).items() if rule.get("goto") == "build"]


class EachStep(Reading):
    def at(self, name):
        """A run whose build is done, at this step."""
        run = self.begin()
        if name not in [step["id"] for step in run.pipeline["steps"]]:
            run.pipeline["steps"].append(blocks()[name] | {"id": name})
        run.step, run.phase = run.index_of(name), ""
        return run, run.current

    def test_a_send_back_counts_once_and_a_retry_of_it_adds_nothing(self):
        self.assertLessEqual({"qa", "proof", "ai-review", "security", "ci", "copilot"}, {name for name, _ in SENDERS})
        for name, verdict in SENDERS:
            with self.subTest(name):
                self.setUp()
                run, step = self.at(name)
                self.engine._follow(run, step, {"goto": "build", "max": 2}, verdict, "See it.")
                run = self.engine.advance(run)
                self.assertEqual((run.current["id"], run.fresh_read["count"]), ("build", 1))
                self.engine._stop_run(run, "The agent died.", "broken")
                self.assertEqual(self.engine.retry(run).fresh_read["count"], 1)

    def capped(self, name, verdict):
        run, step = self.at(name)
        with self.assertRaises(Stop) as stop:
            self.engine._follow(run, step, {"goto": "build", "max": 0}, verdict, "See it.")
        self.engine._stop_run(run, str(stop.exception), "rounds")
        self.engine.save(run)
        self.assertEqual(run.fresh_read.get("count", 0), 0)
        return run

    def test_at_its_cap_it_counts_once_its_findings_go_to_build(self):
        for name, verdict in SENDERS:
            with self.subTest(name):
                self.setUp()
                run = self.engine.send_to(self.capped(name, verdict), "build", "Fix them.")
                self.assertEqual((run.current["id"], run.fresh_read["count"]), ("build", 1))
                self.engine._stop_run(run, "The agent died.", "broken")
                self.assertEqual(self.engine.retry(run).fresh_read["count"], 1)

    def test_at_its_cap_a_new_look_by_the_same_step_counts_none_until_it_sends_back(self):
        for name, verdict in SENDERS:
            with self.subTest(name):
                self.setUp()
                run = self.capped(name, verdict)
                self.assertFalse(fresh_read.holds(self.engine, run))
                self.assertEqual(run.fresh_read.get("count", 0), 0)
                run.stands = "working"
                self.engine._follow(run, run.current, {"goto": "build", "max": 9}, verdict, "See it.")
                self.assertEqual(self.engine.advance(run).fresh_read["count"], 1)


class SecondCheckAtItsCap(test_second_check.Checks):
    def stopped_at_cap(self, count=0):
        run = self.delivery(stands="finished")
        self.tools.statuses[run.agent] = "idle"
        run.loops[second_check.SENDER] = 2
        run.fresh_read = {"count": count}
        self.engine.save(run)
        self.tick()
        self.report(test_second_check.NOT_SAFE)
        self.tick()
        run = self.run_()
        self.assertEqual((run.stands, run.reason_code, run.current["id"], run.fresh_read["count"]), ("stop", "rounds", "build", count))
        return run

    def test_each_way_to_build_the_fix_counts_one(self):
        ways = {
            "retry": lambda run: self.engine.retry(run),
            "a rule of the tick": lambda run: self.engine.retry(run, person=False),
            "resume": lambda run: self.engine.resume(run, person=True),
        }
        for name, act in ways.items():
            with self.subTest(name):
                self.setUp()
                run = act(self.stopped_at_cap())
                self.assertEqual((run.stands, run.current["id"], run.fresh_read["count"]), ("working", "build", 1))
                self.engine._stop_run(run, "The agent died.", "broken")
                self.assertEqual(self.engine.retry(run).fresh_read["count"], 1)

    def test_a_way_past_the_build_counts_none(self):
        for name, act in {"send-to tasks": lambda run: self.engine.send_to(run, "tasks", "Plan it again."), "override": lambda run: self.engine.accept(run)}.items():
            with self.subTest(name):
                self.setUp()
                run = act(self.stopped_at_cap())
                self.assertNotEqual(run.current["id"], "build")
                self.assertEqual((run.fresh_read["count"], "owed" in run.fresh_read), (0, False))

    def clashing(self, count=0):
        """A run stopped at the cap, whose branch then clashes with the one below as the tick moves it."""
        run = self.stopped_at_cap(count)
        below = copy.deepcopy(run)
        below.key, below.stands, below.fresh_read = "DE-0", "finished", {}
        below.branch, below.worktree, below.pr = "DE-0-branch", f"{run.worktree}-below", ""
        self.engine.store.save(below)
        run.below, run.below_head = "DE-0", "0ld0ld0"
        self.engine.save(run)
        self.tools.conflict, self.tools.ancestor = True, False
        run = self.engine.advance(self.engine.restack(run))
        self.assertEqual((run.current["id"], run.phase, run.fresh_read["count"]), ("restack", "prompted", count))
        self.tools.conflict, self.tools.ancestor = False, True
        run.below = ""
        self.engine.save(run)
        return run

    def test_a_clash_the_tick_finds_first_holds_the_third_until_the_build(self):
        run = self.clashing(2)
        run = self.finish_agent(run, run.step_agent, "restack", "VERDICT: DONE\n")
        self.assertEqual((run.current["id"], run.fresh_read["count"], run.fresh_read["state"]), ("build", 3, "reading"))
        self.assertEqual(len(self.tools.reviewers), 1)

    def test_a_clash_fixed_on_the_way_to_the_plan_counts_none(self):
        run = self.clashing()
        self.engine._stop_run(run, "The agent died.", "broken")
        run = self.engine.send_to(run, "tasks", "Plan it again.")
        self.assertEqual((run.current["id"], run.fresh_read["count"], "owed" in run.fresh_read), ("tasks", 0, False))

    def test_the_third_starts_the_reader_before_the_build(self):
        run = self.stopped_at_cap(2)
        before = len(self.tools.prompts)
        run = self.engine.retry(run)
        self.assertEqual((run.fresh_read["count"], run.fresh_read["state"], run.next_prompt), (3, "reading", "fix-check.md"))
        self.engine.advance(run)
        self.assertEqual((len(self.tools.reviewers), len(self.tools.prompts)), (1, before))


if __name__ == "__main__":
    unittest.main()
