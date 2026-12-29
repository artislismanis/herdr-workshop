"""Finding F9 of #1489: a run saved under another spelling of a PR's link still holds the tick."""

import isolation  # noqa: F401
import unittest

import test_merge_by_tick
from test_merge_by_tick import URL
from workshop.merging import hold


class Fixture(test_merge_by_tick.Lands):
    """test_merge_by_tick's finished run and its green PR, with none of its tests."""


for _name in dir(test_merge_by_tick.Lands):
    if _name.startswith("test_"):
        setattr(Fixture, _name, None)


class Finding(Fixture):
    def test_a_run_at_work_on_an_odd_link_holds_the_tick(self):
        self.other("DE-7", stands="working", pr="https://github.com/o/r/pull/09")
        self.assertEqual(hold(self.engine, self.cfg(), URL, "a1"), ("held", "DE-7 isn't finished with it"))


if __name__ == "__main__":
    unittest.main()
