"""docs/reference/terms.md: a Column says how far a work item has got, and a Stage is a group of steps and nothing else."""

import isolation  # noqa: F401
import re
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]


class ColumnWord(unittest.TestCase):
    def test_the_work_items_page_calls_no_column_a_stage(self):
        page = (REPO / "docs/reference/work-items.md").read_text()
        self.assertEqual(re.findall(r"[^.]*\bstages?\b[^.]*", page, re.IGNORECASE), [])


if __name__ == "__main__":
    unittest.main()
