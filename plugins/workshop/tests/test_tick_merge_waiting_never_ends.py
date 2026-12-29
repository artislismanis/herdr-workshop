"""A check that never ends on a PR the tick marked ready is told."""

import isolation  # noqa: F401
import unittest

import test_merge_by_tick
from workshop.engine_base import CI_MINUTES, MERGING
from workshop.merging import finish_merges


class WaitingNeverEnds(test_merge_by_tick.Lands):
    def test_the_tick_gives_up_the_turn_and_says_so(self):
        stuck = test_merge_by_tick.GREEN + [{"name": "deploy", "state": "WAITING", "link": ""}]

        def ready(work, url):
            self.tools.pr.update(isDraft=False)
            self.tools.ci = stuck

        self.tools.mark_ready = ready
        self.tick()
        self.now += 2 * CI_MINUTES * 60
        finish_merges(self.engine, self.cfg())
        self.tick()
        self.assertEqual((self.engine.store.read(MERGING), len(self.tools.notes), self.merged), ({}, 1, []))


for name in [name for name in dir(test_merge_by_tick.Lands) if name.startswith("test_")]:
    setattr(WaitingNeverEnds, name, None)  # its tests run in test_merge_by_tick.py


if __name__ == "__main__":
    unittest.main()
