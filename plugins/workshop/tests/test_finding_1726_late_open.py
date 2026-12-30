"""The time limits of a trial count from when its PR opened: features/merge_together.md."""

import isolation  # noqa: F401
import unittest
from unittest import mock

import test_merge_together
from workshop.shell import Offline


class LateOpen(test_merge_together.World):
    def test_a_trial_pr_that_opens_late_still_gets_its_full_time(self):
        for why, required, late, checks in (("60 minutes", ("ci",), 3700, test_merge_together.RUNNING), ("settle", (), 120, test_merge_together.GREEN)):
            with self.subTest(why):
                self.doCleanups()
                self.setUp()
                self.tools.required = required
                self.add(1)
                self.add(2)
                with mock.patch.object(self.tools, "create_pr", side_effect=Offline("HTTP 502")):
                    self.tick()
                self.now += late
                self.tick()
                [(link, *_)] = self.opened
                self.prs[link]["checks"] = checks
                self.now += 1
                self.tick()
                self.assertEqual([(event["result"], event["why"]) for event in self.kinds("merge_trial")], [], "the PR has been open for one second")


def load_tests(loader, tests, pattern):  # only the new test, not every test of the class it reuses
    return unittest.TestSuite([LateOpen("test_a_trial_pr_that_opens_late_still_gets_its_full_time")])


if __name__ == "__main__":
    unittest.main()
