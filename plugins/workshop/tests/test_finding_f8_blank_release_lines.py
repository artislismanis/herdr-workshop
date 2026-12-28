import isolation  # noqa: F401

import unittest
from unittest import mock

from workshop.engine_base import pr_text
from workshop.pr_folds import lines_on_top

SUMMARY = "**What:** Moves the facts.\n**Why:** They are slow.\n**Context:** The job runs at night.\n**Check before you merge:** Nothing\n"
TEXT = SUMMARY + "\n## Release steps\n\n{steps}\n\n## How to revert\n\nRevert it.\n"


class LinesThatAreNoStep(unittest.TestCase):
    """docs/how-to/deploy.md names them. The `release` gate counts none, so neither does the PR text."""

    def test_open_pr_takes_nothing_and_no_step_goes_on_top(self):
        for steps in ("None.\n\n---", "-", "1.", "___", "<!-- none -->", "- <!-- none -->"):
            with self.subTest(steps):
                body = TEXT.format(steps=steps)
                path = mock.Mock(**{"exists.return_value": True, "read_text.return_value": f"1 Title\n\n{body}"})
                self.assertEqual(pr_text(path, "1", [])[2], "")
                self.assertEqual(lines_on_top(body), "")


if __name__ == "__main__":
    unittest.main()
