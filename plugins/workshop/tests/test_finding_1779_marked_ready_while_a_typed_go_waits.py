"""A typed go on an updated draft still merges it where the person marks the PR ready before the merge does."""

import isolation  # noqa: F401
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import test_typed_go as typed  # noqa: E402
from test_typed_go import URL  # noqa: E402
from workshop.engine_base import CI_SETTLE, MERGING  # noqa: E402
from workshop.merging import finish_merges, save_ahead  # noqa: E402

GAP = {"behind": 1, "base": "b1", "branch": "main", "mergeable": "MERGEABLE", "files": ["a.py"], "theirs": None}


class MarkedReady(typed.Merged):
    def later(self):
        self.now += CI_SETTLE + 1
        finish_merges(self.engine, self.cfg(None, act=()))

    def test_the_merge_waits_for_a_required_check_that_leaving_draft_starts(self):
        self.now = 1e6
        self.engine.clock = lambda: self.now
        self.tools.against_base = lambda url, head: GAP | {"behind": 0}
        self.tools.pr["isDraft"], self.tools.required = True, ("ci", "build")
        green = list(self.tools.ci)
        self.type()
        save_ahead(self.engine, self.cfg(None), URL, "a1", green, GAP)
        self.tools.parented = {"a2": ["a1", "b1"]}
        self.tools.ci_head, self.tools.heads = "a2", ["a2"]
        self.assertIn("It merges once its checks pass", self.go())
        self.tools.pr["isDraft"] = False  # the person did it, and GitHub hasn't listed `build` yet
        self.later()
        self.assertEqual(self.merged, [])
        self.assertTrue(self.engine.store.read(MERGING))
        self.tools.ci = [*green, {"name": "build", "state": "SUCCESS", "link": ""}]
        self.later()
        self.assertEqual((self.merged, self.engine.store.read(MERGING)), ([False], {}))


for name in dir(typed.Merged):  # its own tests run in test_typed_go.py
    if name.startswith("test_"):
        setattr(MarkedReady, name, None)


if __name__ == "__main__":
    unittest.main()
