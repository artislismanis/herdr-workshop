"""A no from the person lets the Principal drop nothing after a fresh read: features/fresh_read.md."""

import isolation  # noqa: F401
import unittest

from workshop import stops
from workshop.features import asks
from test_fresh_read import Reading


class Drop(Reading):
    def test_a_no_does_not_let_the_principal_drop(self):
        run = self.stopped()
        self.engine.principal, self.engine.environ = True, {}
        card = {"ask": "Drop it?", "why_now": ["The read says so."], "options": [[1, "Yes"], [2, "No, keep it"]], "picked": 1, "why": "Advised.", "holds_up": "repo/DE-1."}
        asks.record(self.engine, asks.principal_row("ask|1", {"card": card, "since": "", "number": 1}), "No, keep it", "chat")
        with self.assertRaises(stops.Refused):
            self.engine.drop(run, "Not worth it.")
        self.assertEqual(self.load().stands, "stop")


if __name__ == "__main__":
    unittest.main()
