"""The secret fix in docs/how-to/troubleshooting.md never resets to the base branch, which can have moved on."""

import isolation  # noqa: F401
import re
import unittest
from pathlib import Path

PAGE = Path(__file__).resolve().parents[3] / "docs/how-to/troubleshooting.md"


class Secret(unittest.TestCase):
    def test_the_secret_fix_does_not_reset_to_the_base_branch(self):
        quoting = [part for part in re.split(r"\n\n|\n(?=- )", PAGE.read_text(encoding="utf-8")) if "committed what looks like a secret" in part]
        self.assertTrue(quoting)
        for part in quoting:
            self.assertNotRegex(part, r"git reset --soft (origin/)?<base>")


if __name__ == "__main__":
    unittest.main()
