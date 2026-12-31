"""Finding F1 of the AI review of #1549: your go on a merge is logged under the run, however that run spells the PR link."""

import isolation  # noqa: F401
import unittest
from unittest import mock

import test_merge_by_tick
from test_merge_by_tick import URL


class Fixture(test_merge_by_tick.Lands):
    """test_merge_by_tick's finished run and its green PR, with none of its tests."""


for _name in dir(test_merge_by_tick.Lands):
    if _name.startswith("test_"):
        setattr(Fixture, _name, None)


class Finding(Fixture):
    def test_a_go_is_logged_under_a_run_saved_on_an_odd_link(self):
        self.change(pr="https://github.com/o/r/pull/09")
        with mock.patch.object(self.engine.store, "decided") as decided:
            self.engine.log_go(URL)
        self.assertEqual(decided.call_args.args[1:3], ("repo", self.run_.key))


if __name__ == "__main__":
    unittest.main()
