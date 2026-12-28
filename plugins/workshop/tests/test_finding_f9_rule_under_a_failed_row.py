import isolation  # noqa: F401

import unittest

from workshop.pr_folds import fold

SUMMARY = "**What:** Moves the facts.\n**Why:** They are slow.\n**Context:** The job runs at night.\n**Check before you merge:** Run it.\n"
RULE = "|---|---|---|\n"
HEAD = "| Criterion | Status | Evidence |\n" + RULE


class ARuleLineBetweenTheRows(unittest.TestCase):
    """GitHub draws it as one more row, so each row stays a criterion."""

    def test_each_row_that_is_no_pass_stays_on_top_and_in_the_title(self):
        for name, rows, title in (
            ("at the end", "| It is safe | fail | `t.py` |\n" + RULE, "1 failed"),
            ("between rows", "| It adds | pass | `t.py` |\n" + RULE + "| It is safe | fail | `t.py` |\n", "1 pass, 1 failed"),
        ):
            with self.subTest(name):
                text = fold(f"{SUMMARY}\n## Testing\n\n{HEAD}{rows}")
                self.assertIn("\n- Failed: It is safe\n", text[: text.index("<details>")])
                self.assertIn(f"<summary>Tests and acceptance criteria: {title}</summary>", text)


if __name__ == "__main__":
    unittest.main()
