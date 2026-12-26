"""The message of the check has a space after each full stop."""

import isolation  # noqa: F401
import sys
import unittest
from pathlib import Path

PLUGIN = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PLUGIN))

from workshop import short_paths  # noqa: E402


class Finding(unittest.TestCase):
    def test_no_sentence_runs_into_the_next(self):
        said = short_paths.message({"tool_input": {"command": "cd /w && rm f"}, "cwd": "/start"})
        self.assertIn("no denial", said)
        self.assertNotRegex(said.splitlines()[0], r"\.[A-Z]")


if __name__ == "__main__":
    unittest.main()
