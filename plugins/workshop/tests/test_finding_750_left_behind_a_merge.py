"""A draft the tick leaves to the person stays theirs while another merge in its repo goes first: features/merge_by_tick.md."""

import isolation  # noqa: F401
import unittest

import test_merge_by_tick
from test_merge_by_tick import TOP, URL
from workshop.boardview import Standing
from workshop.engine_base import DROPPED, MERGING
from workshop.merging import saved_tick_merges


class LeftBehindAMerge(test_merge_by_tick.Lands):
    def group(self):
        standing = Standing.of(self.engine.store, self.engine.reviewable, self.engine.clock(), tick_merges=saved_tick_merges(self.engine.store, self.cfg()))
        return [row.group for row in standing.rows if row.url == URL]

    def test_it_stays_under_needs_you(self):
        self.files = [".github/workflows/ci.yml"]
        self.tick()
        self.assertEqual((self.group(), self.engine.store.read(DROPPED)), (["Needs you"], {}))
        self.engine.store.write(MERGING, {TOP: {"run": "", "from": "b1", "approved": "b1"}})
        self.tick()
        self.assertEqual(self.group(), ["Needs you"])


for name in [name for name in dir(test_merge_by_tick.Lands) if name.startswith("test_")]:
    setattr(LeftBehindAMerge, name, None)  # its tests run in test_merge_by_tick.py


if __name__ == "__main__":
    unittest.main()
