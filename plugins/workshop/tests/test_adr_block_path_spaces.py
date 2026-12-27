import isolation  # noqa: F401
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from workshop import adr  # noqa: E402


class BlockPathSpaces(unittest.TestCase):
    def test_two_spaces_in_a_block_path_are_kept(self):
        text = '---\ntype: Decision\ntitle: "T"\ndescription: "d."\nstatus: stable\nx-workshop-paths:\n  - |-\n    docs/my  notes/\n---\n\nContext: x.\n'
        self.assertEqual(adr.read(text)["paths"], ["docs/my  notes/"])


if __name__ == "__main__":
    unittest.main()
