"""The board card of a fresh read recommends nothing the reader advised against: features/fresh_read.md."""

import isolation  # noqa: F401
import unittest

from workshop import stopcards
from test_fresh_read import ANSWER, Reading


class Card(Reading):
    def test_go_on_is_not_recommended_against_the_advice(self):
        for advice in ("drop", "change the design"):
            with self.subTest(advice):
                self.setUp()
                run = self.stopped(ANSWER.replace("go on", advice))
                (self.kept() / "build.md").unlink(missing_ok=True)  # the stand-in writes a card into it, which no build does
                (card,) = stopcards.cards(self.engine, run)
                self.assertNotIn("retry", [command for label, command, _ in card.options if "(recommended)" in label])
                self.assertFalse(card.recommended and card.options[0][1] == "retry")
                self.assertNotIn("does not say what is needed", " ".join(card[2]))


if __name__ == "__main__":
    unittest.main()
