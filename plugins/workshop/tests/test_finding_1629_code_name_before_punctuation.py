"""Punctuation after a code name doesn't make it a secret: features/hide_tokens.md."""

import isolation  # noqa: F401
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from workshop import leaks  # noqa: E402
from workshop.features import hide_tokens  # noqa: E402

# Joined at run time, so no line here looks like a secret to workshop's own scan.
NAMES = ("settings.auth_to" + "ken_v2", "read_agent_to" + "ken_v2_value")
# A Markdown code span, optional chaining, the Rust try mark and a newline written in a string.
TAILS = ("`", "?.value", "?;", "\\n")


class CodeName(unittest.TestCase):
    def test_punctuation_after_a_code_name_is_no_secret(self):
        for value in NAMES:
            for tail in TAILS:
                with self.subTest(value=value, tail=tail):
                    line = "to" + f"ken = {value}{tail}"
                    self.assertEqual(leaks.kind_of(line), "")
                    self.assertEqual(hide_tokens.hide(line), line)


if __name__ == "__main__":
    unittest.main()
