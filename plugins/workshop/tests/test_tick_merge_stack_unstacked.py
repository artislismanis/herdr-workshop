"""The tick merges nothing where a stack it waits on is taken apart: features/merge_by_tick.md."""

import isolation  # noqa: F401
import unittest

import test_tick_merge_stack


class Unstacked(test_tick_merge_stack.Stack):
    def test_a_stack_taken_apart_while_it_waits_is_not_merged(self):
        self.tick()
        self.stack = []
        self.assertEqual((self.later(), self.lands()), ([], []))


for name in [name for name in dir(test_tick_merge_stack.Stack) if name.startswith("test_")]:
    if name != "test_a_stack_taken_apart_while_it_waits_is_not_merged":
        setattr(Unstacked, name, None)  # its tests run in test_tick_merge_stack.py


if __name__ == "__main__":
    unittest.main()
