import isolation  # noqa: F401
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from workshop import adr  # noqa: E402


class HashInBlockPath(unittest.TestCase):
    def test_a_hash_in_a_block_path_is_kept(self):
        text = "---\nx-workshop-paths:\n  - |-\n    docs/issue #4/\n---\n\nContext: x.\n"
        self.assertEqual(adr.read(text)["paths"], ["docs/issue #4/"])


if __name__ == "__main__":
    unittest.main()
