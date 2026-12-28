"""A row keeps the number of its PR where the key of its work item is long."""

import isolation  # noqa: F401
import unittest

from workshop.board import PHONE_WIDTH
from workshop.boardview import WORK, Item, Span, rows_under

AT = 1794214800.0


class LongKey(unittest.TestCase):
    def test_a_narrow_row_keeps_the_number_of_the_pr(self):
        one = Item((0, ""), "", ("stopped", "yellow"), "app/PROJ-1234 #5678", "Fix the tax on a refund that was paid twice", "you", "2026-11-01T10:00:00Z", Span("●"), "Delivery", pr={"url": "u"}, number=1, titled=True)
        lines = rows_under({"Needs you": [one]}, PHONE_WIDTH, AT, WORK)
        self.assertIn("#5678", "\n".join(line.text for line in lines if line.pr))


if __name__ == "__main__":
    unittest.main()
