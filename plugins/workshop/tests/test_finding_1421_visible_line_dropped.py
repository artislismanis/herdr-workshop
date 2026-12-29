"""A line that shows text stays a release step: docs/how-to/deploy.md."""

import isolation  # noqa: F401
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from workshop.engine_after_merge import _steps_by_heading  # noqa: E402


class VisibleLine(unittest.TestCase):
    def test_a_line_with_visible_text_stays_a_step(self):
        for under in (
            "### Backfill these years\n- 2024.\n- 2025.",
            "Set the retention in days to\n90.",
            "Add this line to the page:\n\n    <!-- analytics -->",
            "<!--> Restart it. <!-- x -->",
        ):
            with self.subTest(under):
                lines = under.splitlines()
                self.assertEqual(_steps_by_heading([lines]), [line for line in lines if line])


if __name__ == "__main__":
    unittest.main()
