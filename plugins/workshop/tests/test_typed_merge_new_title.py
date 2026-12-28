"""A new title ends a typed merge go while its merge waits for checks, as a new rating does. features/typed_go.md."""

import isolation  # noqa: F401
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import test_typed_go as typed  # noqa: E402


class NewTitle(typed.Merged):
    def test_a_new_title_ends_a_go_whose_merge_waits(self):
        self.waits()
        self.prs["9"] = typed.PULL | {"title": "Drop it all"}
        self.ticks()
        self.landed(False)


for name in filter(lambda name: name.startswith("test_"), dir(typed.Merged)):
    setattr(NewTitle, name, None)  # those run in their own file

if __name__ == "__main__":
    unittest.main()
