import isolation  # noqa: F401

import unittest
from unittest import mock

from workshop.engine_base import pr_text
from workshop.pr_folds import fold

SUMMARY = "**What:** Moves the facts.\n**Why:** They are slow.\n**Context:** The job runs at night.\n**Check before you merge:** Run it.\n"
TEXT = SUMMARY + "\n## {first}\n\n- run it\n\n### Changes\n\nIt moves.\n\n## How to revert\n\nRevert it.\n"


class SmallHeadingsBelowTheStepsToDoByHand(unittest.TestCase):
    """The prompt of `pr-text` puts those steps first, ahead of a template's `###` sections."""

    def test_they_still_fold_or_the_text_goes_back(self):
        for first in ("Release steps", "After merge"):
            with self.subTest(first):
                body = TEXT.format(first=first)
                path = mock.Mock(**{"exists.return_value": True, "read_text.return_value": f"1 Title\n\n{body}"})
                self.assertTrue(pr_text(path, "1", [])[2] or "<details><summary>Changes: It moves.</summary>" in fold(body), fold(body))


if __name__ == "__main__":
    unittest.main()
