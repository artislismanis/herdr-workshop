"""A go typed after the PR went back to draft is a new go, also where it is for the same commit as the go before it."""

import isolation  # noqa: F401
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import test_typed_go as typed  # noqa: E402
from test_typed_go import URL  # noqa: E402
from workshop.engine_base import CI_SETTLE, MERGING, SECOND_VERDICTS  # noqa: E402
from workshop.merging import finish_merges, save_ahead  # noqa: E402

GAP = {"behind": 1, "base": "b1", "branch": "main", "mergeable": "MERGEABLE", "files": ["a.py"], "theirs": None}


class NewGo(typed.Merged):
    def cfg(self, table=None, act=("merge",)):
        found = super().cfg(table, act)
        found["repos"]["repo"]["second_check"] = ["medium", "high"]
        return found

    def later(self):
        self.now += CI_SETTLE + 1
        finish_merges(self.engine, self.cfg(act=()))

    def test_a_new_go_for_the_same_commit_counts_after_a_return_to_draft(self):
        self.labels("size-s", "risk-medium")
        self.run_.cell, self.now = "S-medium", 1e6
        self.engine.save(self.run_)
        self.engine.clock = lambda: self.now
        self.engine.store.write(SECOND_VERDICTS, {"o/r#9": {"url": URL, "head": "a1", "verdict": "safe"}})
        self.tools.against_base = lambda url, head: GAP | {"behind": 0}
        self.tools.mark_ready = lambda work, url: self.tools.pr.update(isDraft=False)
        green, self.tools.pr["isDraft"] = list(self.tools.ci), True
        self.tools.commit_checks = lambda repo, sha: green
        save_ahead(self.engine, self.cfg(), URL, "a1", green, GAP)
        self.tools.parented = {"a2": ["a1", "b1"]}
        self.tools.ci_head, self.tools.heads = "a2", ["a2"]
        self.type()
        self.assertIn("It merges once its checks pass", self.go())
        self.tools.timeline_events = [{"event": "ready_for_review"}, {"event": "convert_to_draft"}]
        self.now += CI_SETTLE + 1
        self.type()
        self.go()  # the new go, before a tick has ended the old one
        for _ in range(3):
            self.later()
        self.assertEqual((self.merged, self.engine.store.read(MERGING)), ([False], {}))


for name in dir(typed.Merged):  # its own tests run in test_typed_go.py
    if name.startswith("test_"):
        setattr(NewGo, name, None)
