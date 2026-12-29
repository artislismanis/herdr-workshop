"""The old name `land-soon` still runs, the saved files keep their names and the tick picks as before: features/merge_soon.md."""

import isolation  # noqa: F401
import contextlib
import io
import random
import unittest
from unittest import mock

import test_merge_soon
from test_merge_by_tick import GREEN, RED, RUNNING, TOP, URL
from workshop import __main__ as cli
from workshop import features, tools
from workshop.boardview import MERGES_ITSELF, Standing
from workshop.features import merge_soon
from workshop.merging import saved_tick_merges, sole

NAMES = ("merge-soon", "land-soon")
SAVED = ("landing.json", "landing-next.json", "landing-held.json", "landing-verdicts.json", "landing-look.json", "merging.json")


class OldName(test_merge_soon.Process):
    def started(self, name):
        """The command of this name, as the command line runs it."""
        waits = []

        def wait(seconds):
            waits.append(seconds)
            self.now += seconds
            self.assertLess(len(waits), 400, "it never ended")

        self.engine.wait = wait
        with mock.patch.object(merge_soon, "config", self.cfg), mock.patch.object(merge_soon.schedule, "show", lambda: "on"), mock.patch.object(merge_soon, "on_its_own"), contextlib.redirect_stdout(io.StringIO()):
            merge_soon.COMMANDS[name].run(self.engine, self.cfg(), [name], lambda work: work())
        return self.merged

    def test_each_name_makes_the_merge_that_waits(self):
        for name in NAMES:
            with self.subTest(name):
                self.setUp()
                self.waiting_for_the_base()
                self.tip = GREEN
                self.assertEqual(self.started(name), [(URL, "u1")])

    def test_each_name_ends_at_once_while_the_lock_is_held(self):
        self.behind = 0
        self.tick()
        self.tip = GREEN
        for name in NAMES:
            with self.subTest(name), sole(self.engine, "land-soon.lock"):
                self.assertEqual(self.started(name), [])
        self.assertEqual(self.started("merge-soon"), [(URL, "a1")])

    def test_one_process_looks_at_a_time_whichever_names_start(self):
        pick = random.Random(1594)
        for turn in range(50):
            looks = []

            def look(engine):
                looks.append(turn)
                for name in pick.choices(NAMES, k=pick.randrange(1, 4)):
                    self.started(name)

            with self.subTest(turn), mock.patch.object(merge_soon, "allowed_now", look):
                self.started(pick.choice(NAMES))
                self.assertEqual(looks, [turn])

    def test_what_the_old_code_saved_is_read_by_its_name(self):
        self.engine.store.write("landing.json", {URL: {"head": "a1"}})
        self.assertEqual(self.tick(), [])
        self.assertIn("already tried", self.engine.store.read("landing-held.json")[URL])
        for file, saved in (("landing-next.json", {URL: {"from": "a1", "branch": "main", "since": 0, "level": True}}), ("landing-look.json", {"pr": URL, "at": 0})):
            with self.subTest(file):
                self.setUp()
                self.behind, self.tip = 0, GREEN
                self.engine.store.write(file, saved)
                self.assertEqual(self.started("merge-soon"), [(URL, "a1")])
        self.setUp()
        self.behind = 0
        self.tick()
        self.engine.store.write("landing-verdicts.json", {"at": self.now, "prs": {URL: {"kind": "wait", "why": "its checks run"}}, "cells": {URL: "S-low"}})
        standing = Standing.of(self.engine.store, self.engine.reviewable, self.now, tick_merges=saved_tick_merges(self.engine.store, self.cfg()))
        self.assertEqual([(row.group, row.why) for row in standing.rows if row.url == URL], [(MERGES_ITSELF, "its checks run")])

    def after(self, seed, order):
        """What these hooks at the end of a tick did to a state made from this seed."""
        pick = random.Random(seed)
        self.setUp()
        self.behind, self.tip = pick.randrange(2), pick.choice((GREEN, RED, RUNNING))
        self.tools.pr["isDraft"] = pick.random() < 0.7
        if pick.random() < 0.5:
            self.other("DE-2", pr=TOP)
        cfg, hooks = self.cfg(act=pick.choice((("merge-finished", "merge"), ("merge",)))), features.having("tick_ended")
        with mock.patch.object(merge_soon, "on_its_own") as began, contextlib.redirect_stdout(io.StringIO()):
            for name in order:
                hooks[name].tick_ended(self.engine, cfg)
        return self.merged, getattr(self.tools, "updated", []), began.call_args_list, [self.engine.store.read(file) for file in SAVED]

    def test_the_hooks_at_the_end_of_a_tick_pick_as_they_did_under_the_old_file_names(self):
        old = ("merge_by_tick", "merge_soon", "merge_clash")  # the order the old file names sorted in
        new = [name for name in features.having("tick_ended") if name in old]
        self.assertEqual(new, ["merge_by_tick", "merge_clash", "merge_soon"])
        for seed in range(60):
            with self.subTest(seed):
                self.assertEqual(self.after(seed, new), self.after(seed, old))


for name in [name for name in dir(test_merge_soon.Process) if name.startswith("test_") and name not in vars(OldName)]:
    setattr(OldName, name, None)  # test_merge_soon runs them


class Refused(unittest.TestCase):
    def test_a_run_agent_is_refused_both_names_however_they_are_typed(self):
        pick = random.Random(1594)
        for name in NAMES:
            self.assertTrue(tools.refuses_words([name]))
        for _ in range(200):
            command = f"workshop {pick.choice(NAMES)}{pick.choice(('', ' 7', ' --now', '>out', '&', '\tx'))}"
            typed = pick.choice(("{}", "env {}", "env A=1 {}", "sh -c '{}'", 'bash -c "{}"', "cd /tmp && {}", "true; {}")).format(command)
            with self.subTest(typed):
                self.assertTrue(tools.refuses_acting(typed))
                self.assertTrue(tools.refuses_words(command.split()[1:]))

    def test_a_rule_with_one_ending_takes_in_no_other_command(self):
        names = [*cli.COMMANDS, *features.gather("COMMANDS", cli.COMMANDS, "__main__.py")]
        for one in tools.ONE_ENDING:
            self.assertEqual([name for name in names if name.startswith(one)], [one])


if __name__ == "__main__":
    unittest.main()
