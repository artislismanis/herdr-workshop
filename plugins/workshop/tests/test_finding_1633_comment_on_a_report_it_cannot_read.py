"""The `Draft PR ready` comment in a public repo leaves out the notes of the reviewers where workshop can't read what a review found."""

import isolation  # noqa: F401
import unittest

import test_pre_existing_tests as base
from test_pre_existing import finding
from workshop.review import findings

HOLE = finding(summary="Security: a hole")
ODD = f"{HOLE}### How I found it\n\nBy reading the code.\n\n"
NOTES = "## Handover\n\n- MARK the old hole is open.\n\n"
PASS = "VERDICT: PASS\n"


class Comment(base.Old):
    VISIBILITY = "PUBLIC"
    STEPS = ("build", "qa", "ai-review", "security")

    def posted(self):
        self.assertEqual(self.run_.stands, "finished", self.run_.reason)
        text = (self.inbox / "claimed" / "old-bug.log.md").read_text(encoding="utf-8")
        self.assertIn("Draft PR ready", text)
        return text

    def hidden_after(self, first, last=f"## Findings\n\n{PASS}"):
        self.assertIn(None, (findings(first), findings(last)))  # none known, which isn't the same as none
        self.start().turn(first).turn(last)
        self.assertNotIn("MARK", self.posted())

    def test_a_heading_that_is_no_finding_does_not_open_the_guard(self):
        self.hidden_after(f"## Findings\n\n{ODD}{NOTES}{PASS}")

    def test_an_id_used_twice_does_not_open_the_guard(self):
        self.hidden_after(f"## Findings\n\n{HOLE}{HOLE}{NOTES}{PASS}")

    def test_a_report_with_no_findings_section_does_not_open_the_guard(self):
        self.hidden_after(f"## Found\n\n{HOLE}{NOTES}{PASS}")

    def test_the_report_of_security_counts_too(self):
        self.hidden_after(f"## Findings\n\n{NOTES}{PASS}", f"## Findings\n\n{ODD}{PASS}")

    def test_a_report_that_is_there_but_does_not_open_counts_as_a_fault(self):
        self.start().turn(f"## Findings\n\n{NOTES}{PASS}")
        (self.folder / "ai-review-1.md").symlink_to(self.folder / "nowhere.md")
        self.turn(f"## Findings\n\n{PASS}")
        self.assertNotIn("MARK", self.posted())

    def test_reports_it_can_read_with_no_old_fault_still_post_the_notes(self):
        self.start().turn(f"## Findings\n\n{NOTES}{PASS}").turn(f"## Findings\n\n{PASS}")
        self.assertIn("MARK", self.posted())


if __name__ == "__main__":
    unittest.main()
