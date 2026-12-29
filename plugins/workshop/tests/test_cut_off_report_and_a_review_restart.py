"""A PR review run started again keeps a cut off report from getting a round number."""

import isolation  # noqa: F401
import unittest
from unittest import mock

import test_engine_reviews as reviews

CUT = "## Findings\n\n### F2 note: half\n\nVERDICT: COMMENT\n"


class CutOffReportAndARestart(unittest.TestCase):
    URL, details = reviews.Reviews.URL, reviews.Reviews.details
    setUp, start, to_review = reviews.Reviews.setUp, reviews.Reviews.start, reviews.Reviews.to_review

    def again(self, files):
        self.tools.heads = ["one", "two", "three"]
        with mock.patch.object(reviews.PullRequestSource, "details", return_value=self.details):
            run = self.engine.start("r", "pr-7", self.root, "main", reviews.load("review"), reviews.PullRequestSource(self.root), commands={"qa": "make test"}, pr=self.URL, restart=True)
        self.engine.store.record(run, "qa.exit").write_text("0\n", encoding="utf-8")
        return self.engine.advance(run)

    def test_a_cut_off_report_gets_no_round_number(self):
        run = self.to_review(self.start())
        files = self.engine.store.files(run)
        run = self.again(files)
        (files / "ai-review.md").write_text(CUT, encoding="utf-8")
        run.cut_report = "ai-review"  # as an API error leaves it
        self.engine.save(run)
        self.engine.leave(run)
        self.again(files)
        self.assertNotIn(CUT, [path.read_text(encoding="utf-8") for path in files.glob("ai-review-*.md")])


if __name__ == "__main__":
    unittest.main()
