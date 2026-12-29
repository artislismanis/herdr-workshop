"""A rule with its marks unevenly spaced is no release step: docs/how-to/deploy.md."""

import isolation  # noqa: F401
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from workshop.engine_after_merge import _steps_by_heading  # noqa: E402


class UnevenRule(unittest.TestCase):
    def test_a_rule_with_uneven_spaces_opens_no_gate(self):
        for line in ("- --", "* **", "- - --", "* * **", "* - --", "1. - --"):
            with self.subTest(line):
                self.assertEqual(_steps_by_heading([["### On prod", line]]), [])


if __name__ == "__main__":
    unittest.main()
