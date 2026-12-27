import isolation  # noqa: F401
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from workshop import adr  # noqa: E402


class CommentInList(unittest.TestCase):
    def test_a_comment_with_no_space_before_it_does_not_hide_the_adr(self):
        for paths in ("[# the sources, and the tests\n  src/]", "[docs/a ,# b, c\n  src/]"):
            text = f'---\ntype: Decision\ntitle: "T"\ndescription: "d."\nstatus: stable\nx-workshop-paths: {paths}\n---\n\nContext: x.\n'
            with self.subTest(paths=paths):
                self.assertTrue(adr.index({f"{adr.ADRS}/0001-a.md": text}, ["src/a.py"]))


if __name__ == "__main__":
    unittest.main()
