"""A review whose pane closes with half a report does not leave that report as the last review."""

import isolation  # noqa: F401
import unittest

from workshop.pipeline import expand, validate
from fakes import Case

BLOCKS = "## Findings\n\n### F1 blocking: A fault\n\nIn a.py:3.\nTraced to: build\n\nVERDICT: CHANGES_NEEDED\n"


class HalfReportOfAGoneReviewer(Case):
    def ends(self, run, report):
        (self.kept() / f"{run.current['id']}.md").write_text(report, encoding="utf-8")
        self.tools.statuses[run.step_agent or run.agent] = "idle"
        return self.engine.advance(run)

    def test_round_one_stays_the_last_review(self):
        run = self.engine.start("repo", "DE-1", self.root, "main", validate(expand({"steps": ["build", "ai-review"]}, "x")), self.source)
        run = self.ends(run, "Done.\n")
        run = self.ends(self.ends(run, BLOCKS), "Done.\n")
        self.assertEqual((run.stands, run.current["id"]), ("working", "ai-review"), run.reason)
        (self.kept() / "ai-review.md").write_text("## Findings\n", encoding="utf-8")
        self.tools.statuses[run.step_agent] = "gone"
        run = self.engine.advance(run)
        self.now += 600
        run = self.engine.advance(run)
        if run.stands == "stop":
            self.engine.advance(self.engine.retry(run))
        self.assertEqual({path.name: path.read_text(encoding="utf-8") for path in self.kept().glob("ai-review-*.md")}, {"ai-review-1.md": BLOCKS})


if __name__ == "__main__":
    unittest.main()
