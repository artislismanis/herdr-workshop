"""A listed PR of a repo workshop has no table for is refused, and the others still merge: features/merge_by_tick.md."""

import isolation  # noqa: F401
import json
import unittest

import test_merge_wait
from test_merge_wait import URL
from cli_patch import cli_patch
from workshop.engine_base import MERGE_HEADS, MERGES
from workshop.merging import merge_listed

OTHER = "https://github.com/o/elsewhere/pull/3"


def known(cfg, url):
    if "elsewhere" in url:
        raise KeyError("o/elsewhere needs a [repos] table with its path")
    return "repo", "9"


class ListedPrOfNoRepo(test_merge_wait.Waits):
    def setUp(self):
        super().setUp()
        patch = cli_patch("repo_of", side_effect=known)
        patch.start()
        self.addCleanup(patch.stop)
        self.tools.pr["isDraft"] = False
        self.answers = []
        self.tools.approve = lambda url, body: None

    def test_it_is_refused_and_the_run_is_answered(self):
        run = self.engine.start("repo", "DE-0", self.root, "main", test_merge_wait.to_draft(), self.source)
        folder = self.engine.store.files(run)
        (folder / "ask.md").write_text("Ask: Merge both?\nWhy now: They are ready.\nOption 1: Yes. Fast.\nOption 2: No. Safe.\nRecommendation: 1, as they are green.\n", encoding="utf-8")
        self.tools.statuses[run.step_agent or run.agent] = "idle"
        self.engine.advance(run)
        (folder / MERGES).write_text(f"{OTHER}\n{URL}\n", encoding="utf-8")
        (folder / MERGE_HEADS).write_text(json.dumps({OTHER: "a1", URL: "a1"}), encoding="utf-8")
        self.engine.answer = lambda run, text, **kwargs: self.answers.append(text)
        merge_listed(self.engine, self.cfg, self.engine.store.find(run.key))
        self.assertEqual((self.merged, len(self.answers)), (["a1"], 1))
        self.assertIn(OTHER, self.answers[0])
        self.assertEqual([e["pr"] for e in self.engine.store.history() if e["type"] == "merge_held"], [OTHER])
        self.assertFalse((folder / MERGES).exists())


if __name__ == "__main__":
    unittest.main()
