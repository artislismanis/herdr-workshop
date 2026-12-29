"""A fault as the tick marks one layer of a stack ready, with another layer already ready: you're still told what goes wrong. See features/merge_by_tick.md."""

import isolation  # noqa: F401
import unittest

import test_tick_merge_stack
from test_merge_by_tick import RED, RUNNING, TOP, URL
from workshop.engine_base import CI_MINUTES
from workshop.merging import mark_tick_merge
from workshop.shell import ToolError


class FaultOnALayer(test_tick_merge_stack.Stack):
    def fault_on(self, faulty):
        def mark_ready(work, url):
            if url == faulty:
                raise ToolError("gh pr failed: HTTP 502: Bad Gateway")
            self.mark_ready(work, url)

        self.tools.mark_ready = mark_ready

    def fault_on_the_top(self):
        self.fault_on(TOP)
        self.tick()
        self.assertEqual((self.readied, self.told()), ([URL], []))

    def test_a_check_that_fails_on_the_ready_layer_is_told(self):
        self.fault_on_the_top()
        self.checks[URL] = RED
        for _ in range(3):
            self.later()
        self.assertEqual(len(self.told()), 1)

    def test_a_check_that_never_ends_on_the_ready_layer_is_told(self):
        self.fault_on_the_top()
        self.checks[URL] = RUNNING
        for _ in range(3):
            self.later(CI_MINUTES * 60)
        self.assertEqual(len(self.told()), 1)

    def test_a_fault_under_a_ready_top_ends_with_a_notice(self):
        self.fault_on(URL)
        self.prs[TOP]["isDraft"] = False
        mark_tick_merge(self.engine, TOP, ready="b1")
        for _ in range(3):
            self.later(CI_MINUTES * 60)
        self.assertEqual(len(self.told()), 1)


for name in [name for name in dir(test_tick_merge_stack.Stack) if name.startswith("test_") and name not in vars(FaultOnALayer)]:
    setattr(FaultOnALayer, name, None)


if __name__ == "__main__":
    unittest.main()
