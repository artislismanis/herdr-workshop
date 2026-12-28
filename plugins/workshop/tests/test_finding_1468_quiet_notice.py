"""A hit first seen while the run was stopped still gives a notice once the run is finished."""

import isolation  # noqa: F401
import unittest

from test_early_pr import PASS, READY, Early
from workshop.engine_base import CI_MINUTES
from workshop.store import Run

HIT = "`npm-access-token`: `b.py:1`"
RUNNING = [{"name": "test", "state": "PENDING", "link": "https://ci.test/1"}]


class QuietNotice(Early):
    def test_a_finished_run_is_told_of_a_hit_first_seen_while_it_was_stopped(self):
        self.to_review(checks=RUNNING)
        self.engine.store.save(Run(repo="repo", key="DE-0", repo_path=str(self.root), base="main", pipeline={"steps": []}, branch="workshop/DE-0"))
        self.says("ai-review", PASS)
        self.says("pr-text", READY)
        self.later(CI_MINUTES * 60 + 1)
        self.later(CI_MINUTES * 60 + 1)
        self.assertEqual((self.run_.stands, self.at()), ("stop", "ci"), self.run_.reason)
        self.run_.below, self.run_.below_head = "DE-0", "below1"
        self.engine.save(self.run_)
        self.tools.tips = {**self.tools.tips, "workshop/DE-0": "below2"}
        self.tools.heads = ["head9"]
        self.tools.leaked = ([HIT], "")
        self.engine.restack(self.engine.store.load("repo", "DE-1"))
        self.run_ = self.engine.accept(self.engine.store.load("repo", "DE-1"))
        self.assertEqual(self.run_.stands, "finished", self.run_.reason)
        self.assertTrue(any(HIT in e["reason"] for e in self.logged("check_failed")))
        before = len(self.tools.notes)
        self.engine.restack(self.engine.store.load("repo", "DE-1"))
        self.assertEqual(len(self.tools.notes), before + 1, self.tools.notes[before:])


if __name__ == "__main__":
    unittest.main()
