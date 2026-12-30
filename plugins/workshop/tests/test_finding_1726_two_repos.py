"""A result that waits a tick is still logged where another repo logs one first: features/merge_together.md."""

import isolation  # noqa: F401
import unittest
from unittest import mock

import test_merge_together
from workshop.features import merge_together
from workshop.shell import Offline


class TwoRepos(test_merge_together.World):
    def test_a_result_is_logged_though_another_repo_logs_one_before_it(self):
        link = self.begin()
        saved = self.engine.store.read(merge_together.STATE)
        other = saved["repo"]["trial"] | {"branch": "merge-trial/" + "b" * 12, "tip": "b" * 40, "pr": ""}
        self.engine.store.write(merge_together.STATE, saved | {"two": {"trial": other, "tried": []}})
        self.prs[link]["checks"] = test_merge_together.GREEN
        with mock.patch.object(self.tools, "close_pr", side_effect=Offline("HTTP 502")):
            self.tick()  # `repo` has its result and can't close the PR yet, and then `two` ends
        self.tick()
        self.assertEqual(self.prs[link]["state"], "CLOSED")
        self.assertEqual(sorted((event["repo"], event["result"]) for event in self.kinds("merge_trial")), [("repo", "passed"), ("two", "ended")])


def load_tests(loader, tests, pattern):  # only the new test, not every test of the class it reuses
    return unittest.TestSuite([TwoRepos("test_a_result_is_logged_though_another_repo_logs_one_before_it")])


if __name__ == "__main__":
    unittest.main()
