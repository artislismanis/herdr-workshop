"""A tick saves how it ended, and `stale_tick` tells the Principal when none has got through for 30 minutes."""

import isolation  # noqa: F401
import contextlib
import io
import json
import random
import string
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from test_focus import NOW, World, ago  # noqa: E402
from test_principal_wait import WORKSTREAM, Wait  # noqa: E402
from test_tick_install import Ticking  # noqa: E402
from workshop import features, launch, tick, workstreams  # noqa: E402
from workshop.features import focus, principal_wait  # noqa: E402
from workshop.shell import ToolError  # noqa: E402
from workshop.store import TICK_HEALTH, utc  # noqa: E402


def token(rng):
    """A made-up token, built here so that no scan of the commit reads it as a real one."""
    return "ghp" + "_" + "".join(rng.choices(string.ascii_letters + string.digits, k=36))


class Saved(Ticking):
    def setUp(self):
        super().setUp()
        self.now = NOW
        self.engine.clock = lambda: self.now

    def saved(self):
        return self.store.read(TICK_HEALTH)

    def fails(self, message="boom"):
        self.work.side_effect = RuntimeError(message)
        with self.assertRaises(RuntimeError) as raised:
            self.tick(act=())
        self.assertIs(raised.exception, self.work.side_effect)

    def line(self):
        """What `stale_tick` says 31 minutes after the last good tick."""
        look = SimpleNamespace(engine=self.engine, now=self.saved()["good"] + 31 * 60)
        with mock.patch.object(focus.schedule, "show", lambda: "on, every 5min"), mock.patch.object(focus.time, "clock_gettime", lambda clock: 3600.0):
            return "".join(focus.stale_tick(look))

    def test_a_good_tick_and_a_failed_one_are_both_saved(self):
        self.tick(act=())
        self.now += 300
        self.fails()
        self.assertEqual(self.saved(), {"good": NOW, "failed": NOW + 300, "error": "RuntimeError: boom"})

    def test_a_tick_that_never_got_the_lock_is_not_good(self):
        with mock.patch.object(tick, "TICK_WAIT", 0):
            launch.locked(self.store.root, lambda: self.tick(act=()))
        self.work.assert_not_called()
        self.assertEqual(self.saved(), {})

    def test_a_tick_that_did_nothing_as_dns_was_down_is_not_good(self):
        with mock.patch.object(self.fake, "unresolved", lambda hosts: ["github.com"], create=True):
            self.tick(act=())
        self.work.assert_not_called()
        self.assertEqual(self.saved(), {})

    def test_an_error_before_the_lock_is_saved(self):
        with mock.patch.object(tick, "name_check", side_effect=ToolError("no config")), self.assertRaises(ToolError):
            self.tick(act=())
        self.assertEqual(self.saved()["error"], "ToolError: no config")

    def test_a_failed_save_changes_neither_the_error_nor_the_last_hooks(self):
        hook = mock.Mock()
        having = features.having

        def hooks(name):
            return {"spy": SimpleNamespace(tick_last=hook)} if name == "tick_last" else having(name)

        write = self.store.write

        def full(name, data):
            if name == TICK_HEALTH:
                raise OSError("disk full")
            return write(name, data)

        with mock.patch.object(features, "having", hooks), mock.patch.object(self.store, "write", full):
            self.fails()
        hook.assert_called_once()
        self.assertEqual(self.saved(), {})

    def test_no_saved_or_printed_error_holds_a_token(self):
        self.tick(act=())
        self.now += 1
        rng = random.Random(1488)
        for case in range(100):
            secret = token(rng)
            message = "x " * rng.randrange(200) + rng.choice(("", "token=", "Bearer ", "\n", '"')) + secret + rng.choice(("", " after", "\nmore"))
            with self.subTest(case=case, message=message):
                self.fails(message)
                on_disk, line = (self.store.root / TICK_HEALTH).read_text(encoding="utf-8"), self.line()
                for start in range(0, len(secret) - 11):
                    self.assertNotIn(secret[start:start + 12], on_disk + line)
        self.fails(f"bad {token(rng)}")
        self.assertIn("<hidden secret>", self.saved()["error"])
        self.assertIn("<hidden secret>", self.line())

    def test_the_check_reads_back_the_time_and_error_the_tick_saved(self):
        rng = random.Random(23)
        words = ["merge_by_tick.py", "will", "not", "import", '"quoted"', "back\\slash", "é", "\n", "\t", "  "]
        for case in range(100):
            message = " ".join(rng.choices(words, k=rng.randrange(1, 20)))
            with self.subTest(case=case, message=message):
                self.now = NOW + case * 10_000 + rng.randrange(5000)
                self.work.side_effect = None
                self.tick(act=())
                good, self.now = self.now, self.now + rng.randrange(1, 1800)
                self.fails(message)
                said = json.dumps(" ".join(f"RuntimeError: {message}".split()), ensure_ascii=False)
                self.assertEqual(self.line(), f"No tick has got through since {utc(good)}. The last error, at {utc(self.now)}: {said}")

    def test_a_long_error_is_cut(self):
        self.tick(act=())
        self.now += 1
        self.fails("bad " * 1000)
        line = self.line()
        self.assertTrue(line.endswith('bad [...]"'), line)
        self.assertLess(len(line), focus.ERROR_ROOM + 150)


class Line(World):
    def setUp(self):
        super().setUp()
        self.up, self.timer, self.asked = 3600.0, "on, every 5min", []
        for patch in (mock.patch.object(focus.time, "clock_gettime", lambda clock: self.up), mock.patch.object(focus.schedule, "show", self.show)):
            patch.start()
            self.addCleanup(patch.stop)

    def show(self):
        self.asked.append(True)
        return self.timer

    def last_good(self, minutes, **saved):
        self.store.write(TICK_HEALTH, {"good": ago(minutes)} | saved)

    def test_it_prints_at_31_minutes_and_not_at_29(self):
        self.last_good(29)
        self.assertEqual(self.said("stale_tick"), "")
        self.last_good(31)
        self.assertEqual(self.said("stale_tick"), f"No tick has got through since {utc(ago(31))}")

    def test_an_error_from_before_the_last_good_tick_is_left_out(self):
        self.last_good(31, failed=ago(40), error="RuntimeError: old")
        self.assertNotIn("old", self.said("stale_tick"))

    def test_none_while_the_schedule_is_off(self):
        self.timer = "off"
        self.last_good(31)
        self.assertEqual(self.said("stale_tick"), "")

    def test_none_with_no_good_tick_saved_and_systemctl_is_not_asked(self):
        self.store.write(TICK_HEALTH, {"failed": ago(40), "error": "RuntimeError: boom"})
        self.assertEqual((self.said("stale_tick"), self.asked), ("", []))

    def test_none_within_30_minutes_of_a_boot(self):
        self.up = 29 * 60.0
        self.last_good(31)
        self.assertEqual(self.said("stale_tick"), "")

    def test_the_check_changes_nothing(self):
        self.last_good(31)
        before = {path: path.read_bytes() for path in self.store.root.rglob("*") if path.is_file()}
        self.assertTrue(self.said("stale_tick"))
        self.assertEqual({path: path.read_bytes() for path in self.store.root.rglob("*") if path.is_file()}, before)


class Woken(Wait):
    def setUp(self):
        super().setUp()
        self.fake = None
        for patch in (
            mock.patch.object(focus, "CHECKS", [pair for pair in focus.CHECKS if pair[0].__name__ == "stale_tick"]),
            mock.patch.object(focus, "time", SimpleNamespace(clock_gettime=lambda clock: 3600.0, CLOCK_BOOTTIME=0)),
            mock.patch.object(focus.schedule, "show", lambda: "on, every 5min"),
        ):
            patch.start()
            self.addCleanup(patch.stop)
        self.error("first")

    def error(self, said):
        self.store.write(TICK_HEALTH, {"good": NOW - 31 * 60, "failed": self.now, "error": said})

    def test_it_is_told_once_while_it_stands_as_the_error_changes_and_again_once_it_returns(self):
        self.assertIn('"first"', self.wait())
        self.error("second")
        self.later(40, lambda: self.event("base_red", 0, pr="p", checks=["test"]))
        self.assertEqual(self.wait(), "r: the base is red after the merge of p: test")
        self.assertGreaterEqual(self.now - NOW, principal_wait.QUIET)
        self.store.write(TICK_HEALTH, {"good": self.now})
        self.later(10, lambda: self.error("third"))
        self.assertIn('"third"', self.wait())

    def test_a_lead_is_not_told_that_it_cannot_be_read(self):
        (self.store.root / workstreams.FOLDER / WORKSTREAM).mkdir(parents=True)
        self.store.write(f"{workstreams.FOLDER}/{WORKSTREAM}/record.json", {"work_items": [{"work_item": "r/1"}]})
        (self.store.root / TICK_HEALTH).write_text("{", encoding="utf-8")
        state = {"told": {}, "once": [], "standing": {}, "looked": self.now}
        self.assertTrue(list(principal_wait.looked(self.engine, self.cfg, "", state, {})))
        self.assertEqual(list(principal_wait.looked(self.engine, self.cfg, WORKSTREAM, state, {})), [])


if __name__ == "__main__":
    unittest.main()
