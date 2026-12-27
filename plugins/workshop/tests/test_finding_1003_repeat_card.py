"""A repeat stop says so on its card, whatever the report holds: docs/reference/operator.md."""

import isolation  # noqa: F401
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import test_operator  # noqa: E402
from fakes import Case  # noqa: E402
from workshop import operator, stopcards  # noqa: E402

CARD = "## Decision\nAsk: Which API?\nWhy now: It matters.\nOption 1: Old. Cheap.\nOption 2: New. Slow.\nRecommendation: 1, it is checked.\n"


class RepeatStopCard(Case):
    claude = test_operator.Operator.claude

    def setUp(self):
        super().setUp()
        self.calls, self.tagged, self.tools.claude = [], [], self.claude
        self.reply = {"retry": True, "note": "", "why": "Gone."}

    def test_a_report_with_its_own_card_still_says_it_was_retried(self):
        run = operator.look_stopped(self.engine, self.stop_gone(self.start()), {})
        self.engine._stop_run(run, "Agent ws-a-de-1 has gone, so tasks didn't finish.", "broken")
        (self.engine.store.files(run) / "tasks.md").write_text(CARD, encoding="utf-8")
        card = stopcards.cards(self.engine, run)[0]
        self.assertIn(operator.AGAIN.format(step="tasks"), " ".join(card.context))


if __name__ == "__main__":
    unittest.main()
