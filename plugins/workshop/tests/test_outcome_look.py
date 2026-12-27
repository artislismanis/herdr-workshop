"""The slow reads of merged PRs run on their own, so they hold up no tick: features/outcome_look.md."""

import isolation  # noqa: F401
import random
import threading
import unittest
from unittest import mock

import test_tick
from cli_patch import cli_patch
from workshop import __main__ as cli, outcomes, tick
from workshop.features import outcome_look


class OnItsOwn(test_tick.CheckOutcomes):
    def test_a_read_that_never_returns_holds_up_no_tick(self):
        reading, release = threading.Event(), threading.Event()
        commits = self.tools.base_log.return_value

        def stuck(*args):
            reading.set()
            release.wait(60)
            return commits

        self.tools.base_log.side_effect = stuck
        with cli_patch("make_source", return_value=self.source):
            look = threading.Thread(target=outcome_look.outcome_look, args=(self.engine, self.cfg, ["outcome-look"], lambda work: cli.locked(self.root, work)))
            look.start()
            try:
                self.assertTrue(reading.wait(60))
                for _ in range(2):
                    self.tick()
                    self.assertTrue(look.is_alive())
                    self.started.assert_not_called()
                    self.now += 300
            finally:
                release.set()
                look.join(60)

    def test_a_read_that_never_returns_is_ended_before_the_next_look_is_due(self):
        with mock.patch.object(outcome_look.signal, "alarm") as alarm:
            self.look_on_its_own()
        self.assertEqual([call.args[0] for call in alarm.call_args_list], [outcomes.EVERY, 0])

    def test_two_looks_that_end_together_log_each_thing_once(self):
        with cli_patch("make_source", return_value=self.source):
            first = cli.look_outcomes(self.engine, self.cfg)
            self.now += outcomes.EVERY
            second = cli.look_outcomes(self.engine, self.cfg)
            for looked in (first, second):
                cli.check_outcomes(self.engine, self.cfg, looked)
        self.assertEqual([kind for kind, *_ in self.logged()], ["reverted", "followed_up"])

    def test_a_second_look_at_the_same_merged_prs_logs_nothing_twice(self):
        rand = random.Random(1374)
        for number in range(10, 14):
            self.merged(str(number), number)
        merged = outcomes.merged_prs(self.engine.store.history())
        for trial in range(60):
            with self.subTest(trial=trial):
                looked = [tick.Look(one, self.now, reverted=rand.choice(("", "r1", "r2")), fixes=rand.sample(["f1", "f2", "f3"], rand.randint(0, 3)), closed=rand.choice((True, False, None))) for one in rand.sample(merged, rand.randint(1, len(merged)))]
                cli.check_outcomes(self.engine, self.cfg, looked)
                once = self.logged()
                cli.check_outcomes(self.engine, self.cfg, looked)
                self.assertEqual(self.logged(), once)
                named = [(kind, pr, extra if kind == "followed_up" else "") for kind, _, pr, extra in once]
                self.assertEqual(len(named), len(set(named)))
        self.assertEqual({kind for kind, *_ in self.logged()}, {"reverted", "followed_up", "reopened"})

    def test_a_look_killed_halfway_logs_nothing_and_the_next_is_made_in_6_hours(self):
        commits = self.tools.base_log.return_value
        self.tools.base_log.side_effect = SystemExit
        with self.assertRaises(SystemExit):
            self.look_on_its_own()
        self.assertEqual(self.logged(), [])
        self.now += outcomes.EVERY
        self.tools.base_log.side_effect = None
        self.tools.base_log.return_value = commits
        self.tick()
        self.started.assert_called_once_with("outcome-look")

    def test_none_starts_while_githubs_limit_holds(self):
        with mock.patch.object(self.engine, "github_meter") as meter:
            meter.return_value.held.return_value = True
            self.tick()
        self.started.assert_not_called()
        self.assertIsNone(self.engine.store.read(outcomes.STATE).get("looked"))


for name in [name for name in dir(test_tick.CheckOutcomes) if name.startswith("test_")]:
    setattr(OnItsOwn, name, None)  # its tests run in test_tick.py


if __name__ == "__main__":
    unittest.main()
