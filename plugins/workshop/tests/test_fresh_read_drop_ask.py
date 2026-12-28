"""Only a yes to `Drop it?` lets the Principal drop a run after a fresh read: features/fresh_read.md."""

import isolation  # noqa: F401
import unittest

from workshop import stops
from workshop.features import asks
from test_fresh_read import Reading


class DropAsk(Reading):
    def test_a_yes_to_another_question_lets_the_principal_drop_nothing(self):
        cases = {
            "a drop of something else": ("Should the migration drop the old column?", "Yes"),
            "a yes to go on": ("Go on, or drop it?", "Yes, go on"),
        }
        for name, (ask, choice) in cases.items():
            with self.subTest(name):
                self.setUp()
                run = self.stopped()
                self.engine.principal, self.engine.environ = True, {}
                card = {"ask": ask, "why_now": [], "options": [[1, choice]], "picked": 1, "why": "", "holds_up": "repo/DE-1."}
                asks.record(self.engine, asks.principal_row("ask|1", {"card": card, "since": "", "number": 1}), choice, "chat")
                with self.assertRaises(stops.Refused):
                    self.engine.drop(run, "Not worth it.")
                self.assertEqual(self.load().stands, "stop")


if __name__ == "__main__":
    unittest.main()
