"""A 502 on each tick as a PR held before is marked ready: you're still told. See features/merge_by_tick.md, "A fault as the tick marks a PR ready"."""

import isolation  # noqa: F401
import unittest
from unittest import mock

import test_tick_merge_calls
from workshop.engine_base import CI_MINUTES
from workshop.shell import ToolError


class FaultAfterAHold(test_tick_merge_calls.Calls):
    def test_a_502_on_each_tick_after_a_hold_gives_one_notice(self):
        self.change(pushed="h0")  # held for a review of this head, so the tick saves what GitHub said
        self.tick()
        self.tools.mark_ready = mock.Mock(side_effect=ToolError("gh pr failed: HTTP 502: Bad Gateway"))
        self.verdict("PASS", "h9")  # the review ends, and nothing on GitHub changes
        for _ in range(4):
            self.tick()
            self.now += CI_MINUTES * 60
        self.assertEqual(len([note for note in self.tools.notes if "wasn't merged" in note]), 1)


for name in [name for name in dir(test_tick_merge_calls.Calls) if name.startswith("test_") and name not in vars(FaultAfterAHold)]:
    setattr(FaultAfterAHold, name, None)


if __name__ == "__main__":
    unittest.main()
