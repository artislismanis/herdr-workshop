"""Finding F2 of the AI review of #1514: a run at work on another spelling of a PR's link ends a saved merge."""

import isolation  # noqa: F401
import unittest

import test_merge_by_tick
from test_merge_by_tick import URL
from workshop.merging import went_back


class Fixture(test_merge_by_tick.Lands):
    """test_merge_by_tick's finished run and its green PR, with none of its tests."""


for _name in dir(test_merge_by_tick.Lands):
    if _name.startswith("test_"):
        setattr(Fixture, _name, None)


class Finding(Fixture):
    def test_a_run_at_work_on_an_odd_link_ends_the_go(self):
        self.other("DE-7", stands="working", pr="https://github.com/o/r/pull/09")
        self.assertEqual(went_back(self.engine, {"isDraft": False}, URL, "", ""), "Your go ended, as DE-7 is working on the PR.")


if __name__ == "__main__":
    unittest.main()
