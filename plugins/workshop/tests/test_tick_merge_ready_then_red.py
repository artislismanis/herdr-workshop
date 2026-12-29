"""A PR the tick marked ready, whose checks then fail, is told."""

import isolation  # noqa: F401
import unittest

import test_merge_by_tick
from workshop.merging import finish_merges


class ReadyThenRed(test_merge_by_tick.Lands):
    def test_a_check_that_fails_after_the_last_wait_is_told_once(self):
        self.tools.mark_ready = lambda work, url: self.tools.pr.update(isDraft=False)
        self.engine.wait = lambda seconds: setattr(self, "tip", test_merge_by_tick.RUNNING)
        self.tick()
        self.tip, self.tools.ci = test_merge_by_tick.GREEN, test_merge_by_tick.RED
        for _ in range(2):
            finish_merges(self.engine, self.cfg())
            self.tick()
        self.assertEqual((len(self.tools.notes), self.merged), (1, []))


for name in [name for name in dir(test_merge_by_tick.Lands) if name.startswith("test_")]:
    setattr(ReadyThenRed, name, None)  # its tests run in test_merge_by_tick.py


if __name__ == "__main__":
    unittest.main()
