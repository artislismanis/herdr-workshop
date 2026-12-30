"""A green trial whose last look is refused for good still ends at its time limit: features/merge_together.md."""

import isolation  # noqa: F401
import unittest

import test_trial_merge
from test_merge_by_tick import GREEN
from test_merge_clash import git
from workshop.tools import Tools


class StuckTrial(test_trial_merge.World):
    def test_a_read_that_is_refused_for_good_ends_the_trial_at_its_limit(self):
        link = self.begin(1, 2)
        git(self.git.clone, "tag", "origin/main", "HEAD")  # workshop refuses each merge until someone deletes this tag
        self.tools.look_alikes = Tools().look_alikes
        self.prs[link]["checks"] = GREEN
        for _ in range(15):
            self.now += 300
            self.tick()
        self.assertEqual(self.merged, [])
        self.assertEqual([event["result"] for event in self.kinds("merge_trial")], ["ended"])
        self.assertEqual(self.prs[link]["state"], "CLOSED")


def load_tests(loader, tests, pattern):  # only the new test, not every test of the class it reuses
    return unittest.TestSuite([StuckTrial("test_a_read_that_is_refused_for_good_ends_the_trial_at_its_limit")])


if __name__ == "__main__":
    unittest.main()
