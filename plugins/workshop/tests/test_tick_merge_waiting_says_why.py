"""`status` says why a waiting merge of the tick is held."""

import isolation  # noqa: F401
import unittest

import test_merge_by_tick
from workshop.engine_base import CI_MINUTES, TICK_MERGE_HELD
from workshop.merging import finish_merges


class WaitingSaysWhy(test_merge_by_tick.Lands):
    def test_a_base_that_starts_running_is_named(self):
        def ready(work, url):
            self.tools.pr.update(isDraft=False)
            self.tools.ci = test_merge_by_tick.GREEN + [{"name": "eval", "state": "IN_PROGRESS", "link": ""}]

        self.tools.mark_ready = ready
        self.tick()
        self.tools.ci = test_merge_by_tick.GREEN + [{"name": "eval", "state": "SUCCESS", "link": ""}]
        self.tip, self.now = test_merge_by_tick.RUNNING, self.now + CI_MINUTES * 30
        finish_merges(self.engine, self.cfg())
        self.tick()
        self.assertEqual(self.engine.store.read(TICK_MERGE_HELD).get(test_merge_by_tick.URL), "the checks on main haven't all passed")


for name in [name for name in dir(test_merge_by_tick.Lands) if name.startswith("test_")]:
    setattr(WaitingSaysWhy, name, None)  # its tests run in test_merge_by_tick.py


if __name__ == "__main__":
    unittest.main()
