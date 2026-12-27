"""`refused_to` answers as `merge` does, in every case of test_without_me.py, so a check that one gains and the other lacks shows here."""

import isolation  # noqa: F401
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import test_without_me as without_me  # noqa: E402  a module, so its tests don't run again here
from workshop.merging import refused_to  # noqa: E402
from workshop.shell import ToolError  # noqa: E402


class SameAnswer(without_me.Merges):
    def go(self, table=without_me.BOTH, person=False, act=("merge",)):
        saved = sorted((path, path.read_bytes()) for path in self.engine.store.root.rglob("*") if path.is_file())
        said = refused_to(self.engine, self.cfg(table, act), without_me.URL, person)
        self.assertEqual(sorted((path, path.read_bytes()) for path in self.engine.store.root.rglob("*") if path.is_file()), saved)
        try:
            merged = super().go(table, person, act)
        except ToolError as refused:
            if "is a draft" not in str(refused) and "checks pending. Merge" not in str(refused):  # the tick marks a draft ready, and a `ready` line has no check going
                self.assertTrue(said, f"merge() refuses it: {refused}")
            raise
        self.assertEqual(said, "")
        return merged


if __name__ == "__main__":
    unittest.main()
