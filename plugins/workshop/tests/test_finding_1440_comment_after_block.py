import isolation  # noqa: F401
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from workshop import adr  # noqa: E402


class CommentAfterBlock(unittest.TestCase):
    def test_a_comment_at_the_left_edge_stays_out_of_a_block(self):
        text = "---\nstatus: |-\n  deprecated\n# replaced\nx-workshop-paths: [src/]\n---\n\nContext: x.\n"
        self.assertEqual(adr.read(text)["status"], "deprecated")


if __name__ == "__main__":
    unittest.main()
