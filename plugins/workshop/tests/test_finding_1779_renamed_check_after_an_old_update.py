"""A go typed at a green head merges, also where an old update by workshop brought in a CI file that renamed the check."""

import isolation  # noqa: F401
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import test_typed_go as typed  # noqa: E402
from test_typed_go import URL  # noqa: E402
from workshop.engine_base import CI_SETTLE, MERGING, UPDATES  # noqa: E402
from workshop.merging import finish_merges  # noqa: E402


class RenamedCheck(typed.Merged):
    def test_a_go_typed_long_after_the_update_merges(self):
        self.now = 1e6
        self.engine.clock = lambda: self.now
        self.tools.against_base = lambda url, head: {"behind": 0, "base": "b1", "branch": "main", "mergeable": "MERGEABLE", "files": ["a.py"], "theirs": None}
        self.tools.commit_checks = lambda repo, sha: [{"name": "old-ci", "state": "SUCCESS", "link": ""}]
        self.engine.store.write(UPDATES, {URL: [["a1", "b1"]]})
        self.tools.parented = {"a2": ["a1", "b1"]}
        self.tools.ci_head, self.tools.heads = "a2", ["a2"]
        self.type()
        self.go()
        for _ in range(3):
            self.now += CI_SETTLE + 1
            finish_merges(self.engine, self.cfg(None, act=()))
        self.assertEqual((self.merged, self.engine.store.read(MERGING)), ([False], {}))


for name in dir(typed.Merged):  # its own tests run in test_typed_go.py
    if name.startswith("test_"):
        setattr(RenamedCheck, name, None)


if __name__ == "__main__":
    unittest.main()
