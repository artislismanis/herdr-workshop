"""A command in an indented code block is read, as one in a fenced block is."""
import isolation  # noqa: F401
import unittest

from test_tutorial import commands


class IndentedBlock(unittest.TestCase):
    def test_a_command_in_an_indented_block_is_read(self):
        self.assertEqual(commands("Run this:\n\n    workshop nope\n\nThen stop.\n"), ["nope"])


if __name__ == "__main__":
    unittest.main()
