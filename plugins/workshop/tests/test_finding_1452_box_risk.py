"""The box of a gate gives the risk that its click is tied to: features/question_guard.md."""

import isolation  # noqa: F401
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import test_asks  # noqa: E402
from test_principal_box import Box  # noqa: E402
from workshop.features import question_guard  # noqa: E402


class BoxRisk(Box):
    def test_the_box_of_a_fix_on_a_pr_with_no_saved_risk_gives_the_risk_of_now(self):
        with mock.patch.dict(test_asks.PIPELINE, {"steps": [{"id": "ci", "kind": "ci"}]}), mock.patch.object(question_guard.rules, "pr_work_items", return_value=("", {"7": ["risk-high"]}, "")), mock.patch("workshop.engine.Engine.outlet", return_value=self.source):
            self.stop("ci-9", stands="wait", step=0, pr=test_asks.PR, fixing=True, reason="Push the fix?")
            self.assertIn("Risk: high.", self.told("r/ci-9", "Go")[0])


del Box  # or its own tests would run here too


if __name__ == "__main__":
    unittest.main()
