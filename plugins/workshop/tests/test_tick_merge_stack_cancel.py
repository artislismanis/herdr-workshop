"""A cancel on any layer of a waiting stack stops its merge: features/merge_by_tick.md."""

import isolation  # noqa: F401
import unittest

import test_tick_merge_stack
from test_merge_by_tick import URL
from workshop.merging import cancel


class Cancelled(test_tick_merge_stack.Stack):
    def test_a_cancel_on_the_lower_layer_stops_the_stack(self):
        self.tick()
        cancel(self.engine, self.cfg(), URL)
        self.assertEqual((self.later(), self.later(), self.lands()), ([], [], []))


for name in [name for name in dir(test_tick_merge_stack.Stack) if name.startswith("test_")]:
    if name != "test_a_cancel_on_the_lower_layer_stops_the_stack":
        setattr(Cancelled, name, None)  # its tests run in test_tick_merge_stack.py


if __name__ == "__main__":
    unittest.main()
