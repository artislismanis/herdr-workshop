import isolation  # noqa: F401
import shutil
import unittest

import test_engine_planning


class DroppedPartQueued(unittest.TestCase):
    def test_a_yes_that_queues_a_shorter_design_leaves_a_dropped_part_out(self):
        case = test_engine_planning.Prepare("test_a_split_work_item_takes_the_name_of_the_pr_it_builds")
        case.setUp()
        self.addCleanup(case.doCleanups)
        self.addCleanup(shutil.rmtree, case.root, ignore_errors=True)
        case.splitting()
        case.lists("S-low", "M-low", "L-low")
        case.design(case.SPLIT.replace("QUEUE: 1", "QUEUE: hold"))
        queued = []
        case.source.enqueue = queued.append
        again = case.engine.start("r", "prep-7", case.root, "main", test_engine_planning.load("large"), case.source, preparing=True, until=2, restart=True)
        case.agree(case.agree(again), "design", case.SPLIT.replace("PR: Explain the policy\n", ""))
        self.assertIn("prep-8", queued)
        self.assertNotIn("prep-9", queued, "9 was dropped from the design, and the same yes queued it")


if __name__ == "__main__":
    unittest.main()
