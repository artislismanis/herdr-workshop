"""A work item whose risk label was raised out of `without_me.merge` is under Needs you while its PR is held: features/merge_by_tick.md."""

import isolation  # noqa: F401
import unittest

import test_merge_by_tick
from test_merge_by_tick import URL
from workshop.boardview import Standing
from workshop.merging import saved_tick_merges


class RaisedThenHeld(test_merge_by_tick.Lands):
    def test_a_risk_label_raised_after_the_start_needs_you_while_a_reply_run_holds_the_pr(self):
        self.engine.store.event(self.run_, "profiled", cell="S-low", size="S", sized_by="label", risk="low", rated_by="label", decided="workshop", floor="")
        self.labels = ["size-s", "risk-high"]
        self.other("reply-9", state="working", replying=True)
        self.assertEqual(self.tick(), [])
        standing = Standing.of(self.engine.store, self.engine.reviewable, self.engine.clock(), tick_merges=saved_tick_merges(self.engine.store, self.cfg()))
        (row,) = [row for row in standing.rows if row.url == URL]
        self.assertEqual(row.group, "Needs you")


for name in [name for name in dir(test_merge_by_tick.Lands) if name.startswith("test_")]:
    setattr(RaisedThenHeld, name, None)  # test_merge_by_tick runs them


if __name__ == "__main__":
    unittest.main()
