"""A stale report that is a link stops nothing that reads the stale reports, where what it points to goes after the report was set aside."""

import isolation  # noqa: F401
import unittest

import test_design_note
import test_review_merged_pr
from fakes import Case


class TargetGone(test_review_merged_pr.MergedPr):
    def test_a_review_with_a_cut_off_report_ends_once_its_pr_merges(self):
        self.begin()
        run = self.review()
        target = self.root / "elsewhere.md"
        target.write_text("## Findings\n", encoding="utf-8")
        (self.engine.store.files(run) / "second-ai-review.md").symlink_to(target)
        self.tools.statuses[run.step_agent] = "idle"
        self.tools.api_failed = ("API Error: 500", False)
        self.tick()
        run = self.review()
        self.assertEqual((run.stands, run.cut_report), ("stop", "second-ai-review"), run.reason)
        self.tools.api_failed = ("", False)
        run = self.engine.retry(run)
        self.assertEqual(run.stands, "working", run.reason)
        target.unlink()
        self.tools.statuses[run.step_agent] = "idle"
        self.merged()
        self.tick()
        self.assert_no_verdict("No verdict, as")


class TargetGoneAndANote(Case):
    start, build, qa, review, sent = (getattr(test_design_note.Rounds, name) for name in ("start", "build", "qa", "review", "sent"))

    def test_the_builder_is_still_asked_for_a_design_note(self):
        run = self.qa(self.start(), 0)
        self.engine._stop_run(run, "stopped", "broken")
        target = self.root / "elsewhere.md"
        target.write_text("half a report\n", encoding="utf-8")
        (self.kept() / "ai-review.md").symlink_to(target)
        run = self.engine.retry(run, "Build it again.", to="build")
        run = self.qa(self.build(run), 0)
        self.assertEqual(run.current["id"], "ai-review", run.reason)
        target.unlink()
        run = self.review(run)
        run = self.review(self.build(run))
        self.assertEqual(run.current["id"], "build", run.reason)
        self.assertIn(test_design_note.ASKED, self.sent())


if __name__ == "__main__":
    unittest.main()
