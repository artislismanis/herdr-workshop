"""The `Draft PR ready` comment in a public repo leaves out the notes on an old security fault, whatever became of the ledger."""

import isolation  # noqa: F401
import unittest

import test_pre_existing_tests as base
from test_pre_existing import finding
from workshop import findings as ledger

PASS = "## Findings\n\nVERDICT: PASS\n"
OLD = finding(summary="Security: a hole")


def report(found="", closed="", verdict="PASS"):
    notes = "" if verdict != "PASS" else "- MARK the old hole is open.\nRecommendation: approve"
    return f"## Findings\n\n{found}## Addressed\n\n{closed}\n\n## Handover\n\n{notes}\n\nVERDICT: {verdict}\n"


class Comment(base.Old):
    VISIBILITY = "PUBLIC"
    STEPS = ("build", "qa", "ai-review", "security")

    def posted(self):
        return (self.inbox / "claimed" / "old-bug.log.md").read_text(encoding="utf-8")

    def test_a_fault_a_person_accepted_is_still_open_in_the_code(self):
        self.start().turn(report(OLD + finding(id="F2", kind="blocking", summary="A bug"), verdict="CHANGES_NEEDED")).turn(PASS)
        self.assertEqual(self.run_.current["id"], "build")
        self.turn("done").turn(report(closed="- F1 accepted: a person keeps the code as it is\n- F2 fixed: a.py"))
        if self.run_.stands == "working":
            self.turn(PASS)
        self.assertEqual(self.run_.stands, "finished", self.run_.reason)
        self.assertNotIn("MARK", self.posted())

    def test_a_run_sent_back_to_security_keeps_the_report_of_ai_review(self):
        self.start().turn(report(OLD)).turn(PASS)
        self.assertNotIn("MARK", self.posted())
        self.run_.pr = "https://github.com/o/r/pull/7"
        self.run_ = self.engine.send_to(self.run_, "security", "Look at the token check again")
        done, claimed = (self.inbox / folder / "old-bug.md" for folder in ("done", "claimed"))
        if not claimed.exists():  # the inbox put it away when the first draft was ready
            done.rename(claimed)
        self.turn(PASS)
        self.assertEqual(self.run_.stands, "finished", self.run_.reason)
        self.assertNotIn("MARK", self.posted())

    def test_a_ledger_that_does_not_load_counts_as_a_fault(self):
        self.start().turn(report(OLD))
        self.engine.store.record(self.run_, ledger.FILE).write_text("{", encoding="utf-8")
        self.turn(PASS)
        self.assertNotIn("MARK", self.posted())


if __name__ == "__main__":
    unittest.main()
