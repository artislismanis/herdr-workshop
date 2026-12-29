"""A no beside a date after a mark is no clear one, so it ends each go and never the go of one number read out of the date. features/typed_go.md."""

import isolation  # noqa: F401
import unittest

import test_decision_number_go as base
from workshop.features import asks


class DateAfterADash(base.Decisions):
    def test_a_no_beside_a_date_ends_every_go_and_picks_none_out_of_it(self):
        for key, number in (("1", 5), ("2", 15)):
            self.store.write(asks.STATE, self.state() | {"next": number})
            self.gate(key)
            self.assertEqual(self.number(key), str(number))
        for no in ("no -15/2026", "not ready, see /15/2026", "wait --15/2026"):
            with self.subTest(no):
                self.type("approve 5\napprove 15")
                self.assertEqual(len(self.files()), 2)
                said = self.type(no)
                self.assertIn("`workshop approve r/1`", said)
                self.assertIn("`workshop approve r/2`", said)
                self.assertEqual(self.files(), [])


if __name__ == "__main__":
    unittest.main()
