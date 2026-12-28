"""A red main must not send a delivery back to build from the checks beside its reviews."""

import isolation  # noqa: F401
import unittest

from test_early_pr import PASS, READY, Early
from test_red_base import SUMMED, TEST, check, link, log, pytest_lines


class RedMainBesideTheReviews(Early):
    def test_a_test_that_fails_on_main_too_waits_at_ci(self):
        self.tools.required = ["test"]
        ours = [check("workshop (3)", "FAILURE", link(5, 53)), check("test", "FAILURE", link(5, 59))]
        theirs = [check("workshop (2)", "FAILURE", link(1, 12)), check("test", "FAILURE", link(1, 19))]
        for failed, job in ((ours, "workshop (3)"), (theirs, "workshop (2)")):
            self.tools.logs[failed[0]["link"]] = log(job, "workshop", pytest_lines(TEST))
            self.tools.logs[failed[1]["link"]] = log("test", "workshop", SUMMED)
        self.tools.history = ("m1",)
        self.tools.tips = {**self.tools.tips, "main": "m1"}
        self.tools.commit_checks = lambda repo, sha: list(theirs) if sha == "m1" else []

        self.to_review(checks=ours)
        self.says("ai-review", PASS)
        self.assertNotEqual(self.at(), "build", "a red main sent the run back to build")
        self.says("pr-text", READY)
        self.later()

        self.assertEqual((self.at(), self.run_.waits_for_base, self.run_.loops.get("ci", 0), self.builds), ("ci", True, 0, 1), self.run_.reason)


if __name__ == "__main__":
    unittest.main()
