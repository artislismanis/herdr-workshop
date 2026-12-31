"""A typed go waits for the checks of an updated commit, also where the merge command names that commit."""

import isolation  # noqa: F401
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import test_typed_go_after_an_update as after  # noqa: E402
from test_typed_go import URL  # noqa: E402
from workshop.engine_base import MERGING  # noqa: E402
from workshop.features import typed_go  # noqa: E402
from workshop.merging import merge  # noqa: E402
from workshop.shell import ToolError  # noqa: E402


class NamesTheCommit(after.AfterAnUpdate):
    def named(self, sha="a2"):
        self.engine.person = False
        try:
            typed_go.merges(self.engine, self.cfg(), URL, lambda **bound: merge(self.engine, self.cfg(), URL, sha, **bound))
        except ToolError:
            pass  # a refusal merges nothing either, and leaves the go free

    def test_no_merge_before_the_checks_of_the_updated_commit_are_listed(self):
        self.tools.required = ()
        for saved in (True, False):
            for ready in (True, False):
                with self.subTest(saved=saved, ready=ready):
                    self.begin(draft=not ready)
                    if not saved:
                        self.engine.store.write(MERGING, {})
                    self.tools.ci = []  # GitHub lists none right after the push
                    self.now += 1
                    self.named()
                    self.assertEqual(self.merged, [])
                    self.tools.ci = self.green
                    self.named()
                    self.lands()


for name in dir(after.AfterAnUpdate):  # its own tests run in test_typed_go_after_an_update.py
    if name.startswith("test_"):
        setattr(NamesTheCommit, name, None)


if __name__ == "__main__":
    unittest.main()
