"""A line that opens with code in triple backticks is text, not a fence: features/question_guard.md."""

import isolation  # noqa: F401
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import test_gate_background  # noqa: E402


class BacktickLine(test_gate_background.Background):
    def test_it_stays_in_the_steps_and_in_what_the_change_does(self):
        found = self.steps("## Release steps\n\n- Upload it.\n\n```make deploy``` on prod\n", "- Upload it.", work_item_md="# 1: T\n\n```make deploy``` ships it.\n")
        self.assertIn("make deploy", " ".join(found))
        self.assertIn("make deploy", self.lines("What it does: ")[0])


if __name__ == "__main__":
    unittest.main()
