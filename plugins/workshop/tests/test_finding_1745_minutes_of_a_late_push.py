"""A PR that a trial left open counts as a merge of its own: features/merge_together.md, "Minutes for each merge"."""

import isolation  # noqa: F401
import unittest

from workshop.features import merge_together
from workshop.store import utc


class LatePush(unittest.TestCase):
    def test_a_pr_the_trial_left_open_counts_at_its_own_merge(self):
        week = 1767571200  # Monday 5 January 2026

        def at(minute, kind, key, **fields):
            return {"repo": "a", "key": key, "type": kind, "at": utc(week + minute * 60)} | fields

        def merged(minute, key):
            return at(minute, "merged", key, merged_at=week + minute * 60)

        events = [
            *(at(0, "finished", key, pr=f"u{key}") for key in "1234"),
            merged(1, "1"),
            at(21, "merge_trial", "merge", result="passed", prs=["u2", "u3", "u4"]),
            merged(21, "2"),
            merged(21, "3"),
            merged(51, "4"),  # a push in the last second kept it out of the merge of the trial
        ]
        self.assertEqual(merge_together.merge_minutes(events)["2026-01-05"], {"median_minutes": 10.0, "merges": 3})

if __name__ == "__main__":
    unittest.main()
