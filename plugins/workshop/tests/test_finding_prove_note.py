"""The commands page holds no note on `prove` or `figure`, which are feature commands: features/release_steps.md."""

import isolation  # noqa: F401
import unittest

import test_feature_commands as commands


class Page(unittest.TestCase):
    def test_the_commands_page_opens_no_line_with_a_feature_command(self):
        self.assertEqual(commands.Notes.noted(self, commands.PAGE.read_text(encoding="utf-8")), [])


if __name__ == "__main__":
    unittest.main()
