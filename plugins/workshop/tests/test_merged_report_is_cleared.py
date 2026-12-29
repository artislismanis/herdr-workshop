"""A PR merged while a review is stopped hands no word of an old security fault to the follow-ups or the learning sweep."""

import isolation  # noqa: F401
import json
import unittest

import test_follow_ups_acceptance as filing
import test_pre_existing_tests as base
from test_pre_existing import finding
from workshop import learn
from workshop.store import Run

MARK = "zanzibar"


class Merged(base.Old):
    VISIBILITY = "PUBLIC"
    STEPS = ("build", "qa", "open-pr", "ai-review", "security", "pr-text")

    def setUp(self):
        super().setUp()
        self.git("checkout", "-qb", "workshop/old-bug")
        self.tools.tip = lambda work, branch: self.git("rev-parse", "HEAD").strip()

    def merged(self, verdict):
        """The review has written its report, and stops before workshop checks it. Then the PR merges."""
        self.assertEqual(self.run_.current["id"], "security")
        (self.folder / "security.md").write_text(f"## Findings\n\n{finding(summary=f'Security: {MARK}')}VERDICT: {verdict}\n", encoding="utf-8")
        self.engine._stop_run(self.run_, "you stopped it", "rule")
        self.engine.save(self.run_)
        self.engine.store.write("follow-ups.json", {"since": "2026-01-01T00:00:00Z"})
        self.engine._merged(self.run_, {"state": "MERGED", "mergedBy": {"login": "a"}, "headRefOid": "abc", "mergeCommit": {"oid": "def"}, "baseRefName": "main"})

    def test_the_call_that_drafts_follow_ups(self):
        self.start("ai-review").review(finding(id="F3", summary="Slow rows"))
        self.merged("PASS")
        (call,) = self.tick({"drafts": [filing.draft("F3", "Speed up the rows")]})
        self.assertIn("Slow rows", call["prompt"])
        self.assertNotIn(MARK, call["prompt"])

    def test_the_files_of_the_learning_sweep(self):
        self.start("security")
        self.merged("CHANGES_NEEDED")
        sweep = Run(repo="repo", key="sweep-learn-1", repo_path=str(self.repo), base="main", pipeline={"steps": []}, sweeping="learn")
        self.engine.store.save(sweep)
        learn.gather(self.engine.store, sweep, self.now, self.engine._cleaner, self.engine.tools.escape)
        swept = {str(path): path.read_text(encoding="utf-8") for path in self.engine.store.files(sweep).rglob("*") if path.is_file()}
        self.assertTrue(swept)
        self.assertNotIn(MARK, json.dumps(swept))


if __name__ == "__main__":
    unittest.main()
