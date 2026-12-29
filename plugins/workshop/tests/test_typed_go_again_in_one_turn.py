"""A go typed again during the same turn holds the facts as they are at the second message. features/typed_go.md."""

import isolation  # noqa: F401
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import test_principal_box as boxes  # noqa: E402
import test_typed_go as typed  # noqa: E402


class AgainInOneTurn(typed.Typed):
    def test_a_go_typed_again_in_the_same_turn_counts_after_the_first_one_ended(self):
        for what, ends in (("a new title", lambda: setattr(self.source, "title", "Drop it all")), ("a day later", lambda: setattr(self, "now", self.now + boxes.DAY))):
            with self.subTest(what):
                self.turn += 1
                self.heard("queue #7")
                self.write(typed.user("queue #7"))
                ends()
                self.refuses()
                self.assertIn("is saved", self.heard("queue #7"))  # the same prompt id, as the turn still runs
                self.write(typed.mid_turn("queue #7"))
                self.assertEqual(self.queue(), "Queued r/7.")
                self.source.held.remove("ai")


if __name__ == "__main__":
    unittest.main()
