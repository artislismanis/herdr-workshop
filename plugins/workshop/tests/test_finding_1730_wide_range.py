"""A no beside a range of numbers reads the runs no more often than a no beside one number. A command reads each message after the go. features/typed_go.md."""

import isolation  # noqa: F401
import unittest
from unittest import mock

import test_decision_number_go as base
from workshop.features import asks
from workshop.store import Store

PARTS = ("question", "reasons", "background", "options", "title", "commit")


class WideRange(base.Decisions):
    def test_a_range_reads_the_runs_no_more_often_than_one_number(self):
        self.gate()
        self.listed()
        closed = {str(n): {"ident": f"run|r/{n}|1", "called": f'r/{n} "Fix it"', "read": dict.fromkeys(PARTS, "0" * 12)} for n in range(100, 141)}
        self.store.write(asks.STATE, self.state() | {"closed": closed})
        self.assertEqual(asks.ident_of(self.store, "120"), "run|r/120|1")
        reads = {}
        self.type(f"approve {self.number('1')}")
        for text in ("don't touch line 120", "don't touch lines 100-140"):
            with mock.patch.object(Store, "all", autospec=True, side_effect=Store.all) as every:
                self.assertEqual(self.type(text), "")
                self.assertEqual(self.counting(), [])
            reads[text] = every.call_count
        one, many = reads.values()
        self.assertLessEqual(many, one + 3, reads)


if __name__ == "__main__":
    unittest.main()
