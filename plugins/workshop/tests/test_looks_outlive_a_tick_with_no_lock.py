import isolation  # noqa: F401
import contextlib
import fcntl
import io
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import test_operator  # noqa: E402

from workshop import tick  # noqa: E402


class NoLock(unittest.TestCase):
    def test_the_next_tick_uses_what_the_operator_found_without_asking_again(self):
        world = test_operator.Operator("setUp")
        world.setUp()
        self.addCleanup(world.doCleanups)
        engine = world.engine
        world.asking()
        quiet = ("name_check", "read_limits", "warm_work_items", "check_chat", "poll", "sync_checkouts", "score")
        patches = [mock.patch.object(tick, name, return_value=None) for name in quiet] + [
            mock.patch.object(tick, "warm_watched", return_value={}),
            mock.patch.object(tick, "open_health", return_value=({}, "")),
            mock.patch.object(tick, "tick", lambda engine, cfg, consulted, batch: tick.ask_operator(engine, cfg, consulted)),
            mock.patch.object(tick, "TICK_WAIT", 0),
            mock.patch.object(tick.workstream_lead, "collect"),
            mock.patch.object(tick.features, "having", return_value={}),
        ]
        for patch in patches:
            patch.start()
            self.addCleanup(patch.stop)
        with contextlib.redirect_stdout(io.StringIO()):
            with (engine.store.root / "lock").open("w") as held:
                fcntl.flock(held, fcntl.LOCK_EX)
                tick.timed_tick(engine, {}, engine.store.root)
            tick.timed_tick(engine, {}, engine.store.root)
        self.assertEqual((len(world.calls), engine.store.load("repo", "DE-1").stands), (1, "working"))


if __name__ == "__main__":
    unittest.main()
