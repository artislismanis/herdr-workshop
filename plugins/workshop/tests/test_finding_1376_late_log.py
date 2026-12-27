import isolation  # noqa: F401

import sys
import unittest
from datetime import UTC, datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import test_page  # noqa: E402


class LateLog(unittest.TestCase):
    def test_a_merge_logged_days_late_with_no_saved_pr_is_not_done_today(self):
        case = test_page.Page("test_the_command_writes_five_parts_and_prints_the_full_path")
        case.setUp()
        self.addCleanup(case.doCleanups)
        earlier = datetime.now(UTC) - timedelta(days=2)
        case.save("1", stands="finished", pr=test_page.PR, left_as="merged")
        case.store.note("r", "1", "merged", pr=test_page.PR, by="someone", approved=True, merged_at=earlier.timestamp())
        self.assertEqual(case.part("Done today", case.tick()), "Nothing.")
