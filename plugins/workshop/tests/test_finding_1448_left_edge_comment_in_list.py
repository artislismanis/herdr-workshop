import isolation  # noqa: F401
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from workshop import adr  # noqa: E402


class LeftEdgeCommentInList(unittest.TestCase):
    def test_a_left_edge_comment_ends_a_block_in_a_list(self):
        for comment in ("    # src/old/", "      # src/old/"):
            with self.subTest(comment=comment):
                found = adr.read(f"---\nx-workshop-paths:\n  - |-\n    docs/\n# off for now\n{comment}\n  - lib/\n---\n\nContext: x.\n")
                self.assertEqual((found["paths"], found["unread"]), (["docs/", "lib/"], False))


if __name__ == "__main__":
    unittest.main()
