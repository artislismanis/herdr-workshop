"""An extra reviewer of the panel runs commands and reads files, so it is told to give full paths."""

import isolation  # noqa: F401
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from test_panel import Panel  # noqa: E402


class FullPaths(Panel):
    def test_an_extra_reviewer_is_told_to_give_full_paths(self):
        self.to_verify()
        self.assertTrue(self.tools.reviewers)
        for reviewer in self.tools.reviewers:
            prompt = (reviewer["folder"] / "prompt.md").read_text(encoding="utf-8")
            self.assertIn("Give the full path in every shell command and file tool call, reads too. Never `cd` and then use a short path.", prompt)


if __name__ == "__main__":
    unittest.main()
