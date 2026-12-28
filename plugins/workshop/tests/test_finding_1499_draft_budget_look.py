"""A question cap that counts the spend on follow-up work items must fail its test: docs/reference/operator.md, "Follow-up work items"."""

import isolation  # noqa: F401
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import test_followups  # noqa: E402
from workshop import operator  # noqa: E402


class DraftBudgetLook(unittest.TestCase):
    def test_a_question_cap_that_counts_draft_spend_fails_the_test(self):
        real = operator.spent_today

        def shared(engine, step="operator", stops=False):
            drafts = real(engine, "follow-ups") if step == "operator" and not stops else 0.0
            return real(engine, step, stops) + drafts

        named = test_followups.Followups("test_a_spent_draft_budget_leaves_a_question_its_look")
        result = unittest.TestResult()
        with mock.patch.object(operator, "spent_today", shared):
            named.run(result)
        self.assertEqual(result.testsRun, 1)
        self.assertFalse(result.wasSuccessful(), "the test passes while draft spend counts against daily_usd")


if __name__ == "__main__":
    unittest.main()
