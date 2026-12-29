"""A run on hold for too long gets an `on_hold` line, and each hold is timed and logged: features/focus.md and features/hold.md."""

import isolation  # noqa: F401
import json
import random
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from test_focus import NOW, ago, at, World  # noqa: E402
from test_principal_wait import Wait  # noqa: E402
from workshop.engine import Engine  # noqa: E402
from workshop.features import focus, hold  # noqa: E402
from workshop.store import utc  # noqa: E402


def line(reason="Design is open", minutes=241, key="r/1"):
    return f'{key} has been on hold since {utc(ago(minutes))}: "{reason}"'


def held_run(world, **fields):
    return world.run_(**{"stands": "stop", "hold_reason": "Design is open", "hold_since": ago(241)} | fields)


class Line(World):
    def test_only_a_hold_past_the_limit_gets_one(self):
        for minutes, said in ((240, ""), (241, line())):
            with self.subTest(minutes):
                held_run(self, hold_since=ago(minutes))
                self.assertEqual(self.said("on_hold"), said)

    def test_the_config_changes_the_limit(self):
        held_run(self, hold_since=ago(61))
        self.cfg["focus"] = {"on_hold": 60}
        self.assertEqual(self.said("on_hold"), line(minutes=61))

    def test_the_reason_cannot_pass_for_a_line(self):
        held_run(self, hold_reason='Ok"\nr/9 is fine')
        self.assertEqual(self.said("on_hold"), f"r/1 has been on hold since {utc(ago(241))}: {json.dumps(chr(32).join(['Ok' + chr(34), 'r/9 is fine']))}")

    def test_a_question_a_snooze_or_a_wait_on_data_leaves_it_out(self):
        card = {"ask": "Go on?", "why_now": [], "options": [], "picked": None, "why": "", "holds_up": "r/1."}
        ways = {
            "question": ({}, "asks.json", {"rows": {"lead|1|x": {"number": 1, "since": at(1), "card": card}}}),
            "snoozed": ({}, "snoozed.json", {"r/1": {"until": NOW + 60, "change": None}}),
        }
        for way, (fields, file, data) in ways.items():
            with self.subTest(way):
                run = held_run(self, **fields)
                if way == "snoozed":
                    data["r/1"]["change"] = focus.change_of(run)
                self.store.write(file, data)
                self.assertEqual(self.said("on_hold"), "")
                self.store.write(file, {})
                self.assertEqual(self.said("on_hold"), line())
        held_run(self, on_data=True)
        self.assertEqual(self.said("on_hold"), "")

    def test_a_fresh_read_left_with_the_principal_counts_from_its_stop(self):
        self.run_(stands="stop", reason="Pick one", reason_code="fresh-read", fresh_read={"owner": "principal"})
        for minutes, said in ((240, ""), (241, line("Pick one"))):
            with self.subTest(minutes):
                self.store.log.path.write_text("", encoding="utf-8")
                self.event("stop", minutes)
                self.assertEqual(self.said("on_hold"), said)

    def test_a_hold_with_no_time_counts_from_the_first_look_and_keeps_it(self):
        rand = random.Random(1626)
        run = held_run(self, hold_since=0.0)
        saved = self.store.path("r", "1").read_text(encoding="utf-8")
        for _ in range(50):
            self.store.write(focus.HOLDS, {})
            first = NOW + rand.randrange(10**6)
            self.engine.clock = lambda first=first: first
            self.assertEqual(self.said("on_hold"), "")
            later = first + 241 * 60 + rand.randrange(10**6)
            self.engine.clock = lambda later=later: later
            for _ in range(2):
                self.assertEqual(self.said("on_hold"), f'r/1 has been on hold since {utc(first)}: "Design is open"')
        self.assertEqual(self.store.path(run.repo, run.key).read_text(encoding="utf-8"), saved)


class Times(World):
    """What a save does to the time of a hold."""

    def setUp(self):
        super().setUp()
        self.now = NOW
        self.engine.clock = lambda: self.now
        self.engine.holdable = lambda run: Engine.holdable(self.engine, run)
        self.engine.delivered = lambda run: Engine.delivered(self.engine, run)

    def save(self, run):
        Engine._save_timed(self.engine, run)

    def logged(self):
        return [e["type"] for e in map(json.loads, self.store.log.path.read_text(encoding="utf-8").splitlines()) if e["type"].startswith("hold_")]

    def read_run(self):
        return self.store.load("r", "1")

    def test_a_hold_is_timed_and_logged_and_starts_again_on_a_new_one(self):
        run = self.run_(stands="stop")
        run.hold_reason = "first"  # as a note sets it, with no time
        self.save(run)
        self.assertEqual((self.read_run().hold_since, self.logged()), (NOW, ["hold_began"]))
        self.now += 60
        self.save(run)
        self.assertEqual((self.read_run().hold_since, self.logged()), (NOW, ["hold_began"]))
        self.engine.save = self.save
        self.engine.store.find = lambda key: self.read_run()
        hold.hold(self.engine, ["hold", "r/1", "second"])
        self.assertEqual((self.read_run().hold_since, self.logged()), (NOW + 60, ["hold_began", "hold_over", "hold_began"]))

    def test_any_way_a_hold_ends_leaves_no_time_and_a_new_one_counts_from_itself(self):
        rand = random.Random(1626)
        run = self.run_(stands="stop")
        held, since, began, over = False, 0.0, 0, 0
        for _ in range(200):
            self.now += rand.randrange(1, 10**4)
            run.hold_reason = rand.choice(["", "why", run.hold_reason])
            self.save(run)
            if run.hold_reason and not held:
                since, began = self.now, began + 1
            over += held and not run.hold_reason
            held = bool(run.hold_reason)
            self.assertEqual(self.read_run().hold_since, since if held else 0.0)
        self.assertEqual((self.logged().count("hold_began"), self.logged().count("hold_over")), (began, over))

    def test_the_saved_time_reads_back_and_an_old_run_still_loads(self):
        rand = random.Random(1626)
        run = self.run_(stands="stop")
        for _ in range(50):
            run.hold_since = rand.uniform(0, 2 * NOW)
            self.store.save(run)
            self.assertEqual(self.read_run().hold_since, run.hold_since)
        path = self.store.path("r", "1")
        saved = json.loads(path.read_text(encoding="utf-8"))
        del saved["hold_since"]
        path.write_text(json.dumps(saved), encoding="utf-8")
        self.assertEqual(self.read_run().hold_since, 0.0)


class Wakes(Wait):
    def setUp(self):
        super().setUp()
        self.fake = None
        self.store.write(focus.TOP, {})

    def told(self):
        return [text for text in self.wait().splitlines() if " on hold since " in text]

    def test_a_hold_wakes_once_and_a_new_one_wakes_again(self):
        self.fake = [("on_hold", line(), False)]
        self.assertEqual(self.wait(), line())
        self.ends(minutes=120)  # past the 30 minutes of quiet, in a wait that started again
        self.assertEqual(self.wait(), "The end")
        new = line(minutes=500)
        self.later(1, lambda: self.fake.insert(0, ("on_hold", new, False)))
        self.assertEqual(self.wait(), new)


del Wait, World

if __name__ == "__main__":
    unittest.main()
