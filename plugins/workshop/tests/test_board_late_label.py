"""A work item the tick rates into `without_me.merge` is under Merging by itself, whatever it lacked as its run started: features/merge_by_tick.md."""

import isolation  # noqa: F401
import unittest

import test_merge_by_tick
from test_merge_by_tick import URL
from workshop.boardview import MERGES_ITSELF, Standing
from workshop.engine_base import VERDICTS
from workshop.merging import saved_tick_merges


class AfterAWait(test_merge_by_tick.Lands):
    def test_a_risk_label_added_after_the_start_keeps_the_row_merging_by_itself(self):
        self.engine.store.event(self.run_, "profiled", cell="S-low", size="S", sized_by="label", risk="low", rated_by="default", decided="workshop", floor="")
        self.tip = [{"name": "ci", "state": "PENDING"}]
        self.assertEqual(self.tick(), [])
        self.assertEqual(self.engine.store.read(VERDICTS)["prs"][URL]["kind"], "wait")
        standing = Standing.of(self.engine.store, self.engine.reviewable, self.engine.clock(), tick_merges=saved_tick_merges(self.engine.store, self.cfg()))
        (row,) = [row for row in standing.rows if row.url == URL]
        self.tip = test_merge_by_tick.GREEN
        self.assertEqual(self.tick(), [(URL, "a1")], "the tick merges it")
        self.assertEqual(row.group, MERGES_ITSELF)


for name in [name for name in dir(test_merge_by_tick.Lands) if name.startswith("test_")]:
    setattr(AfterAWait, name, None)  # test_merge_by_tick runs them


if __name__ == "__main__":
    unittest.main()
