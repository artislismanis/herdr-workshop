import isolation  # noqa: F401
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from workshop import adr  # noqa: E402


class PathSpaces(unittest.TestCase):
    def test_two_spaces_in_an_unquoted_path_are_kept(self):
        text = '---\ntype: Decision\ntitle: "T"\ndescription: "d."\nstatus: stable\nx-workshop-paths:\n  - docs/my  notes/\n---\n\nContext: x.\n'
        self.assertTrue(adr.index({f"{adr.ADRS}/0001-a.md": text}, ["docs/my  notes/a.md"]))


if __name__ == "__main__":
    unittest.main()
