"""A failed read still counts where another merge in the repo goes first on the tick between: features/merge_by_tick.md."""

import isolation  # noqa: F401
from unittest import mock

import test_merge_by_tick
from test_merge_by_tick import RUNNING, TOP, URL
from workshop.engine_base import MERGING, VERDICTS
from workshop.shell import ToolError


class FailedReadAroundAQueuedTick(test_merge_by_tick.Lands):
    def kind(self):
        self.tick()
        return self.engine.store.read(VERDICTS)["prs"][URL]["kind"]

    def unreadable(self):
        def fails(url):
            raise ToolError("gh api failed: HTTP 404")

        return mock.patch.object(self.tools, "open_stack", fails)

    def test_the_second_failed_read_moves_it_to_needs_you(self):
        self.tip = RUNNING
        with self.unreadable():
            self.assertEqual(self.kind(), "wait")
        self.engine.store.write(MERGING, {TOP: {}})
        self.tick()
        self.engine.store.write(MERGING, {})
        with self.unreadable():
            self.assertEqual(self.kind(), "leave")


for name in [name for name in dir(test_merge_by_tick.Lands) if name.startswith("test_")]:
    if name not in vars(FailedReadAroundAQueuedTick):
        setattr(FailedReadAroundAQueuedTick, name, None)  # its tests run in test_merge_by_tick.py
