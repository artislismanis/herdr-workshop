"""A review begun again over an old report with no read rights doesn't stay open once its PR merges."""

import isolation  # noqa: F401
import unittest

import test_review_merged_pr


class OldUnreadable(test_review_merged_pr.MergedPr):
    def test_a_review_begun_again_ends_once_its_pr_merges(self):
        self.begin()
        self.report("## Findings\n")
        run = self.review()
        report = self.engine.store.files(run) / "second-ai-review.md"
        report.chmod(0)
        self.tick()
        self.assertEqual(self.review().stands, "stop")
        self.engine.throttle.held = "the usage limit is close"
        delivery = self.delivery()
        delivery.reviewed_by = ""
        self.engine.save(delivery)
        run = self.begin()
        self.assertEqual((run.stands, run.phase, report.exists()), ("working", "", True), run.reason)
        self.merged()
        self.tick()
        failed = [event["reason"] for event in self.engine.store.events(run) if event["type"] == "check_failed"]
        self.assertNotEqual(self.review().stands, "working", failed)


if __name__ == "__main__":
    unittest.main()
