"""A PR that `merge-soon` merges is tried against the other green PRs first, so the merge names the ones it leaves to fix."""

import isolation  # noqa: F401
import unittest
from unittest import mock

import test_merge_soon
from test_merge_by_tick import GREEN, RUNNING, TOP, URL
from workshop.features import merge_clash


class TrialBeforeLandSoon(test_merge_soon.Process):
    def setUp(self):
        super().setUp()
        self.other("DE-2", pr=TOP)
        self.tools.pair_clashes = ["docs/log.md"]
        checks = self.tools.checks
        self.tools.checks = lambda url: ("c1", list(GREEN)) if url == TOP else checks(url)
        patch = mock.patch.object(merge_clash, "shared", return_value={})
        patch.start()
        self.addCleanup(patch.stop)

    def test_the_merge_names_the_pr_it_leaves_to_fix(self):
        self.waiting_for_the_base()
        self.assertEqual(self.tools.updated, [(URL, "a1")])
        self.tools.ci = RUNNING
        merge_clash.settle(self.engine, merge_clash.consult(self.engine, self.cfg()))  # a tick, while the new head is checked
        green = self.now + 400

        def passes():
            self.tip, self.tools.ci = GREEN, GREEN

        self.process({green: passes})
        self.assertEqual([(e["pr"], e["needs_fix"]) for e in self.logged("merged_by_tick")][:1], [(URL, [TOP])])


for name in [name for name in dir(test_merge_soon.Process) if name.startswith("test_")]:
    if name not in vars(TrialBeforeLandSoon):
        setattr(TrialBeforeLandSoon, name, None)


if __name__ == "__main__":
    unittest.main()
