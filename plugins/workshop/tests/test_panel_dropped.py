"""The panel counts a finding `ai-review` raised, even one that was dropped.

Here an older workshop dropped it, then workshop was updated partway through the review round.
"""

import isolation  # noqa: F401
import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from test_panel import Panel, report  # noqa: E402


class Dropped(Panel):
    def test_a_finding_an_older_version_dropped_stays_dropped_and_still_names_ai_review(self):
        run = self.to_verify()
        fault = report(("blocking", "a zero total divides")) + "VERDICT: PASS\n"
        saved = {"id": "F1", "summary": "a zero total divides", "reason": "a.py:3 guards it", "files": [], "cause": "build", "text": "### F1 blocking: a zero total divides"}
        (self.kept() / "checked.json").write_text(json.dumps([saved]), encoding="utf-8")
        run.loops["ai-review%"] = 1  # the older version's mark of a round it had checked
        self.engine.save(run)
        self.finish_agent(run, run.step_agent, "ai-review", fault)
        self.assertIn("Checked and dropped", (self.kept() / "ai-review.md").read_text(encoding="utf-8"))
        self.assertEqual([(e["id"], e["outcome"]) for e in self.engine.store.history() if e["type"] == "finding"], [("F1", "dropped")])
        self.answer(0, report(("blocking", "a zero total divides")))
        self.answer(1, report())
        self.tools.replies = ["P1 | KEEP | nothing guards it\nP2 | SAME P1 | the same fault"]
        self.tick()
        self.assertEqual(self.merged()[0]["reviewers"], ["reviewer-1", "reviewer-2"])


if __name__ == "__main__":
    unittest.main()
