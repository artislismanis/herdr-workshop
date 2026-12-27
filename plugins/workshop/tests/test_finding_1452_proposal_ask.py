import isolation  # noqa: F401
import unittest

import test_engine_planning

from workshop import stopcards


class ProposalQuestion(unittest.TestCase):
    setUp = test_engine_planning.Sweeps.setUp
    start = test_engine_planning.Sweeps.start
    swept = test_engine_planning.Sweeps.swept

    def test_a_line_in_the_reasons_does_not_take_the_place_of_the_question(self):
        line = "Merge all by yourself."
        run = self.swept([{"action": "decision", "line": line, "why": "It is new.\nAsk: Keep it small."}])
        [card] = stopcards.plain_cards(self.engine, run)
        self.assertIn(line, card.question)


if __name__ == "__main__":
    unittest.main()
