"""The config page gives the token a read-only agent gets when `read_only_token_file` is left out."""

import isolation  # noqa: F401
import unittest
from pathlib import Path

from workshop.tools import token_vars

PAGE = Path(__file__).resolve().parents[3] / "docs/reference/config.md"


class ReadOnlyDefault(unittest.TestCase):
    def test_the_default_names_the_agent_token(self):
        self.assertEqual(token_vars("agent", "", True), token_vars("agent", "", False))
        row = next(line for line in PAGE.read_text(encoding="utf-8").splitlines() if line.startswith("| `read_only_token_file` |"))
        self.assertIn("agent", row.split("|")[-2], "with `agent_token_file` set, the default is that token")


if __name__ == "__main__":
    unittest.main()
