"""A note lets go of the run only where the comment gives its whole reason: features/late_findings.md."""

import isolation  # noqa: F401
import unittest

from test_late_findings import FIXED, FOUND, Late


class CutReason(Late):
    def test_a_note_whose_reason_the_comment_cuts_short_holds(self):
        reason = "The name matches the page. " * 12 + "The zero case still divides."
        self.ends((FIXED, {"id": "F2", "reason": reason}), FOUND)
        (text,) = self.look()
        given_whole = reason.rstrip(".") in text
        self.assertTrue(given_whole or self.now_().findings_told == "up", (self.now_().findings_told, text))


if __name__ == "__main__":
    unittest.main()
