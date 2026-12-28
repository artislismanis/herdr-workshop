import isolation  # noqa: F401
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import test_asks  # noqa: E402
from workshop import stopcards  # noqa: E402
from workshop.engine import Engine  # noqa: E402

REPORT = "## Decision\n\nAsk: Drop the old table?\nOption 1: Drop it.\nOption 2: Keep it.\nRecommendation: 2, both readers checked.\n\n## Needs you\n\nPick whether the old table goes.\n"


class UnparsedCard(unittest.TestCase):
    setUp = test_asks.Listed.setUp
    save = test_asks.Listed.save
    stop = test_asks.Listed.stop

    def test_a_card_that_does_not_parse_still_says_what_its_report_needs(self):
        engine = mock.Mock(store=self.store, **{"budget.return_value": None})
        engine.choices = lambda found: Engine.choices(engine, found)
        engine.targets = lambda found: Engine.targets(engine, found)
        path = self.store.files(self.save()) / "verify.md"
        path.write_text(REPORT, encoding="utf-8")
        run = self.stop(reason=f"The review needs your call. See {path}.")
        [card] = stopcards.cards(engine, run)
        self.assertIn("Pick whether the old table goes.", " ".join(card.context))


if __name__ == "__main__":
    unittest.main()
