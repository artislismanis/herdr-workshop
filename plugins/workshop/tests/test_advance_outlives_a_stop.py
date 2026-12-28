"""The `advance` a step command starts can be the one that waits, so stopping that command must not take it along."""

import isolation  # noqa: F401
import os
import sys
import time
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))

from test_advance_line import PLUGIN, Home, until  # noqa: E402
from workshop.line import waiting  # noqa: E402
from workshop.tools import Tools  # noqa: E402


class Stopped(Home):
    def test_a_stop_of_a_finished_command_leaves_its_advance_waiting(self):
        lock = self.hold()
        finished = self.home / "exit"
        with mock.patch.dict(os.environ, self.env):
            pid, _ = Tools().start_command("true", self.home, self.home / "log", finished, then=f"{PLUGIN / 'bin' / 'workshop'} advance")
        until(lambda: finished.exists() and self.queue() and waiting(self.root))
        self.ends(self.workshop("advance"))  # an event that counts on the one that waits
        Tools().stop_command(pid)
        time.sleep(1)
        alive = waiting(self.root)
        lock.close()
        until(lambda: not waiting(self.root))
        self.assertTrue(alive, "the stop killed the advance that the second one left its event with")


if __name__ == "__main__":
    unittest.main()
