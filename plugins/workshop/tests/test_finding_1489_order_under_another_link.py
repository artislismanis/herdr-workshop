"""Finding F2 of #1489: an order to merge in, or a PR below, holds a PR under each spelling of its link."""

import isolation  # noqa: F401
import unittest

import test_merge_by_tick
from test_merge_by_tick import URL
from workshop.merging import merge
from workshop.shell import ToolError

LINKS = (URL, "https://www.github.com/o/r/pull/9", "https://github.com/o/r/pull/09")


class Fixture(test_merge_by_tick.Lands):
    """test_merge_by_tick's finished run and its green PR, with none of its tests."""


for _name in dir(test_merge_by_tick.Lands):
    if _name.startswith("test_"):
        setattr(Fixture, _name, None)


class Finding(Fixture):
    def held(self, said, **fields):
        self.tools.pr.update(isDraft=False)
        self.tools.closes = lambda url: {"DE-1": ["size-s", "risk-low"]}
        self.change(**fields)
        for link in LINKS:
            with self.subTest(link), self.assertRaisesRegex(ToolError, said):
                merge(self.engine, self.cfg(), link)
        self.assertEqual(self.merged, [])

    def test_an_order_to_merge_in_holds_each_spelling(self):
        self.held("merges only after", merge_after="the release is out.")

    def test_a_pr_below_holds_each_spelling(self):
        self.held("sits on the PR for DE-0", below="DE-0")


if __name__ == "__main__":
    unittest.main()
