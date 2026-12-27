"""Only Markdown code is read: indented prose is not, and an indented block in a quote or list is."""
import isolation  # noqa: F401
import unittest

from test_tutorial import commands


class IndentedLines(unittest.TestCase):
    def test_only_an_indented_code_block_is_read(self):
        self.assertEqual(commands("- Look:\n    - Open workshop now.\n"), [])
        self.assertEqual(commands("- Look:\n\n    Open workshop now.\n"), [])
        self.assertEqual(commands("Look here.\n    Open workshop now.\n"), [])
        self.assertEqual(commands("> Run this:\n>\n>     workshop nope\n"), ["nope"])
        self.assertEqual(commands("- Run:\n\n      workshop nope\n"), ["nope"])


if __name__ == "__main__":
    unittest.main()
