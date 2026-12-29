"""A run sent back to `security` keeps the old faults that `ai-review` found, as that review does not run again."""

import isolation  # noqa: F401
import unittest

import test_pre_existing_tests as base
from test_pre_existing import finding
from workshop import followups

PASS = "## Findings\n\nVERDICT: PASS\n"


class SentBack(base.Old):
    STEPS = ("build", "qa", "ai-review", "security")

    def test_an_old_fault_still_gets_its_draft(self):
        self.start().review(finding(summary="An old bug")).turn(PASS)
        self.assertEqual(self.run_.stands, "finished", self.run_.reason)
        self.assertEqual(list(followups.due(self.engine, self.run_, {})), ["F1"])
        self.run_.pr = "https://github.com/o/r/pull/7"
        self.run_ = self.engine.send_to(self.run_, "security", "Look at the token check again")
        self.assertEqual(self.run_.current["id"], "security")
        done, claimed = (self.inbox / folder / "old-bug.md" for folder in ("done", "claimed"))
        if not claimed.exists():  # the inbox put it away when the first draft was ready
            done.rename(claimed)
        self.turn(PASS)
        self.assertEqual(self.run_.stands, "finished", self.run_.reason)
        self.assertIn("F1", followups.due(self.engine, self.run_, {}))


if __name__ == "__main__":
    unittest.main()
