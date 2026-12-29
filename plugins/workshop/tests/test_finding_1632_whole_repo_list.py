"""The list of `whole_repo` holds the tests that walk every feature command."""

import isolation  # noqa: F401
import unittest
from pathlib import Path

LIST = Path(__file__).with_name("whole_repo.txt")


class Listed(unittest.TestCase):
    def test_the_walks_of_every_feature_command_are_listed(self):
        listed = {Path(line).name for line in LIST.read_text(encoding="utf-8").splitlines()}
        self.assertEqual({"test_command_help.py", "test_feature_commands.py"} - listed, set())


if __name__ == "__main__":
    unittest.main()
