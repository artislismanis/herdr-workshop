"""Your go on a conflicting PR with a key file starts the fix, and waits for it: features/without_me.md."""

import isolation  # noqa: F401
import contextlib
import io
import unittest
from unittest import mock

import test_land
from cli_patch import cli_patch
from test_land import URL
from workshop.engine_base import DROPPED, MERGING
from workshop.merging import finish_merges, merge


class GoOnConflict(test_land.Lands):
    def setUp(self):
        super().setUp()
        self.files = ["CLAUDE.md"]
        self.tools.pr["isDraft"] = False
        self.tools.against_base = lambda url, head: {"behind": 1, "base": "b1", "branch": "main", "mergeable": "CONFLICTING", "files": self.files, "theirs": None}

    def test_your_go_starts_the_fix_and_waits_for_it(self):
        cfg = self.cfg(act=("merge-finished", "merge", "fix"))
        self.engine.person = True

        def begin(*args):
            self.other("conflict-9", pr=URL, stands="working", fixing=True)
            return mock.Mock(key="conflict-9")

        with cli_patch("begin_fix_conflict", side_effect=begin):
            said = merge(self.engine, cfg, URL, "a1")
        self.assertIn("conflict-9 fixes it first", said)
        self.engine.person = False
        with contextlib.redirect_stdout(io.StringIO()):
            finish_merges(self.engine, cfg)
        self.assertEqual((list(self.engine.store.read(MERGING)), self.engine.store.read(DROPPED)), ([URL], {}))


for name in [name for name in dir(test_land.Lands) if name.startswith("test_") and name not in GoOnConflict.__dict__]:
    setattr(GoOnConflict, name, None)  # its tests run in their own file


if __name__ == "__main__":
    unittest.main()
