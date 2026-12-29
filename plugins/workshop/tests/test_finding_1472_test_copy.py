"""A test run in the test copy of a work item is a test run of that work item."""

import isolation  # noqa: F401
import json
import os
import time
import unittest
from unittest import mock

import test_core_pool  # as a module, so its tests aren't collected here again
from test_suite_line import scripted
from workshop import tools as workshop_tools


class TestCopy(test_core_pool.Pool):
    def copy(self):
        """What `workshop test-copy r/1 ...` leaves: the folder, and the note beside it."""
        copy = self.home / ".herdr" / "worktrees" / "test-copies" / "r-1-abcd1234"
        copy.mkdir(parents=True)
        note = {"agent": "reviewer", "session": "11111111-2222-3333-4444-555555555555", "repo": "r", "work_item": "1"}
        copy.with_name(f"{copy.name}.json").write_text(json.dumps(note), encoding="utf-8")
        return copy

    @unittest.skipIf(test_core_pool.CORES < 4, "needs four cores")
    def test_the_test_copy_of_the_top_item_gets_cores_as_the_top_item_does(self):
        self.size(4)
        other, copy = self.run_of("2"), self.copy()
        self.run_of("1")
        self.top("r/1")
        self.hold("a", cwd=other)
        self.assertEqual(len(self.has("a")["cores"]), 2)
        self.hold("b", cwd=copy)
        self.assertEqual(len(self.has("b")["cores"]), 2)

    def test_a_wait_in_a_test_copy_counts_as_a_wait_of_its_run(self):
        own, copy = self.run_of("1"), self.copy()
        self.hold("a", cwd=self.run_of("2"))
        self.has("a")
        began = time.time()
        waiting = self.wrap(*scripted(self.tmp, "pass"), cwd=copy)
        self.queued(waiting)
        time.sleep(1)
        self.release("a")
        waiting.communicate(timeout=test_core_pool.PATIENCE)
        with mock.patch.dict(os.environ, {"HOME": str(self.home), "XDG_STATE_HOME": str(self.tmp / "state")}):
            self.assertGreater(workshop_tools.Tools().waited_for_cores(own, began, time.time()), 0.5)


if __name__ == "__main__":
    unittest.main()
