import isolation  # noqa: F401
import unittest

import test_engine_planning


class SecondSplit(unittest.TestCase):
    def test_a_second_split_calls_no_part_free_that_was_filed_blocked(self):
        case = test_engine_planning.Prepare("test_a_split_work_item_takes_the_name_of_the_pr_it_builds")
        case.setUp()
        self.addCleanup(case.doCleanups)
        self.addCleanup(case.tearDown)
        filed, _ = case.splitting()
        case.design(case.SPLIT)
        again = case.engine.start("r", "prep-7", case.root, "main", test_engine_planning.load("large"), case.source, preparing=True, until=2, restart=True)
        case.agree(case.agree(again), "design", case.SPLIT.replace("X-Small (1 Day)", "alone"))
        self.assertEqual([blocker for _, blocker, _, _ in filed], ["7", "8"])  # PR 2's work item is still blocked by 7
        said = case.work_item.reports[-1]
        self.assertIn("Split into one work item per PR", said)
        self.assertNotIn("8 needs none of the others", said)
        self.assertNotIn("PR 2 is 8 and waits for none", said)


if __name__ == "__main__":
    unittest.main()
