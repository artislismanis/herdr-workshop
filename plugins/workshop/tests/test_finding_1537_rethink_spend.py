"""A rethink that ends a build past the line must stop the run for spend."""

import isolation  # noqa: F401
import unittest

from test_note import PLAIN, Noted


class RethinkSpend(Noted):
    def test_a_rethink_that_ends_a_build_past_the_line_stops_for_spend(self):
        spent = self.tools.spent
        self.tools.spent = lambda *window: {**spent(*window), "usd": 45.0}
        self.engine.budget_for = lambda run: 0
        self.to_build(PLAIN)
        self.engine.budget_for = lambda run: 20
        self.engine.principal = True
        prompted = len(self.tools.prompts)
        self.engine.rethink(self.load())
        self.assertEqual((self.load().over_budget, len(self.tools.prompts)), (True, prompted), self.load().reason)


if __name__ == "__main__":
    unittest.main()
