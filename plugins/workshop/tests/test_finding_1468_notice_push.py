"""A secret that a tick's notice names isn't pushed by a later tick whose scan fails."""

import isolation  # noqa: F401
import unittest

from test_early_pr import GREEN, PASS, READY, Early
from workshop.store import Run

HIT = "`npm-access-token`: `b.py:1`"


class NoticePush(Early):
    def test_a_failed_scan_does_not_push_what_the_notice_named(self):
        self.to_review()
        self.engine.store.save(Run(repo="repo", key="DE-0", repo_path=str(self.root), base="main", pipeline={"steps": []}, branch="workshop/DE-0"))
        self.says("ai-review", PASS)
        self.says("pr-text", READY)
        self.tools.ci = GREEN
        self.later()
        self.assertEqual(self.run_.stands, "finished", self.run_.reason)
        self.run_.below, self.run_.below_head = "DE-0", "below1"
        self.engine.save(self.run_)
        self.tools.tips = {**self.tools.tips, "workshop/DE-0": "below2"}
        self.tools.ancestor = False
        self.tools.heads = ["head9"]
        self.tools.leaked = ([HIT], "")
        self.engine.restack(self.engine.store.load("repo", "DE-1"))
        self.assertTrue(any(HIT in e["reason"] for e in self.logged("check_failed")))
        self.assertEqual(getattr(self.tools, "forced", []), [])
        self.tools.ancestor = True
        self.tools.leaked = ([], "`gitleaks` skipped: it took too long")
        self.engine.restack(self.engine.store.load("repo", "DE-1"))
        self.assertEqual(getattr(self.tools, "forced", []), [])


if __name__ == "__main__":
    unittest.main()
