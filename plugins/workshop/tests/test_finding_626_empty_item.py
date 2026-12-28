"""An empty list item ends at a blank line, and an escaped mark before a code span doesn't hide it."""
import isolation  # noqa: F401
import unittest

from test_tutorial import commands


class MissedCode(unittest.TestCase):
    def test_code_that_markdown_reads_is_read(self):
        self.assertEqual(commands("A \\\\`workshop nope`\n"), ["nope"])
        self.assertEqual(commands("A \\``workshop nope`\n"), ["nope"])
        self.assertEqual(commands("A \\` mark, then `workshop nope`.\n"), ["nope"])
        self.assertEqual(commands("-\n\n    workshop nope\n"), ["nope"])
        self.assertEqual(commands("1.\n\n    workshop nope\n"), ["nope"])
        self.assertEqual(commands("> -\n>\n>     workshop nope\n"), ["nope"])
        self.assertEqual(commands("-\n\n    ```\n  Open workshop now.\n"), [])
        self.assertEqual(commands("-\n  Run:\n\n      workshop nope\n"), ["nope"])


if __name__ == "__main__":
    unittest.main()
