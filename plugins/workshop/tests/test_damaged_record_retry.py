"""A damaged record of a review's checks keeps no retry or restart from starting the review again."""

import isolation  # noqa: F401
import unittest
from unittest import mock

import test_pre_existing_tests as base


class Damaged(base.Old):
    def damaged(self):
        self.start("ai-review")
        (self.folder / "checked.json").write_text("{", encoding="utf-8")
        self.review()
        self.assertEqual((self.run_.current["id"], self.run_.stands), ("ai-review", "stop"))

    def test_a_retry_starts_the_review_with_a_new_record(self):
        self.damaged()
        self.run_ = self.engine.retry(self.run_)
        self.assertEqual((self.run_.current["id"], self.run_.stands), ("ai-review", "working"), self.run_.reason)
        self.assertEqual((self.folder / "checked-1.json").read_text(encoding="utf-8"), "{")

    def test_a_restart_begins_a_new_attempt(self):
        self.damaged()
        with mock.patch.object(self.engine, "_clear_branch"):
            self.run_ = self.engine.start("repo", "old-bug", self.repo, "main", self.run_.pipeline, self.engine.source_for(self.run_), commands=self.COMMANDS, restart=True)
        self.assertEqual((self.run_.current["id"], self.run_.stands), ("build", "working"), self.run_.reason)


if __name__ == "__main__":
    unittest.main()
