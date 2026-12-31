"""A trial PR takes a place in the search of your open PRs, so the saved list is short while the search was full."""

import isolation  # noqa: F401
import unittest
from unittest import mock

from test_board_reads_aside import World  # noqa: E402
from workshop import backlog, prs  # noqa: E402

URL = "https://github.com/o/r/pull/7"  # open, and the first one past what the search gives


def node(number, branch):
    return {"number": number, "title": f"PR {number}", "url": f"https://github.com/o/r/pull/{number}", "isDraft": True, "updatedAt": "2026-10-01T00:00:00Z", "mergedAt": None, "state": "OPEN", "reviewDecision": None, "baseRefName": "main", "headRefName": branch, "isCrossRepository": False, "author": {"login": "me"}, "repository": {"name": "r"}, "commits": {"nodes": [{"commit": {"oid": "abc1234def", "statusCheckRollup": None}}]}, "reviews": {"nodes": []}, "reviewRequests": {"nodes": []}, "reviewThreads": {"nodes": []}, "comments": {"nodes": []}}


def github(body, fragment="", **how):
    """One full search of your open PRs, one of them a trial, and nothing in the other lists."""
    alias = body.split("\n")[1].partition(":")[0]
    found = [node(900, "merge-trial/0123abcd-0123456789ab")] + [node(number, f"work/{number}") for number in range(901, 900 + prs.MINE)]
    return {"viewer": {"login": "me"}, alias: {"nodes": found if alias == "mine" else []}}


class TrialFillsTheSearch(World):
    def test_an_open_pr_past_a_full_search_with_a_trial_in_it_is_not_over(self):
        with mock.patch.object(prs, "ask", side_effect=github):
            saved = backlog.poll({"repos": {}}, self.store, lambda: 200.0)
        self.assertEqual(saved["prs"]["error"], "")
        self.board.reload()
        self.assertFalse(self.board.ended(URL))


if __name__ == "__main__":
    unittest.main()
