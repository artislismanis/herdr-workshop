"""A free slot under `max_waiting` with each queued work item blocked."""

import isolation  # noqa: F401
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from test_engine import FakeTools
from workshop.features import slots
from workshop.store import SNAPSHOT, Store


class MaxWaiting(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.store = Store(Path(tmp.name))
        self.engine = mock.Mock(store=self.store, holds={}, verdicts={}, next_up={}, clock=time.time, tools=FakeTools(self.store.root))
        self.engine.throttle.hold_new.return_value = ""
        self.cfg = {"repos": {"a": {}}, "max_active": 1, "max_waiting": 1}

    def queue(self, *keys):
        """The board saved these as queued, and `2` as blocked by `3`."""
        self.store.write(SNAPSHOT, {"repos": {"a": {"items": [{"key": key, "column": "queued"} for key in keys], "links": {"2": [{"key": "3"}]}}}})

    def look(self, load=""):
        with mock.patch.object(slots, "your_pile", return_value="1 waiting on you"), mock.patch.object(slots, "load_held", return_value=load):
            return slots.look(self.engine, self.cfg)

    def test_only_blocked_work_items_read_blocked(self):
        self.queue("2")
        self.assertEqual(self.look(), ("blocked", ""))

    def test_a_ready_work_item_or_max_load_still_reads_held(self):
        self.queue("2", "4")
        self.assertEqual(self.look(), ("held", "max_waiting"))
        self.queue("2")
        self.assertEqual(self.look(load="load 20")[0], "held")
        self.engine.throttle.hold_new.return_value = "47% used"
        self.assertEqual(self.look(), ("held", "usage limits"))


if __name__ == "__main__":
    unittest.main()
