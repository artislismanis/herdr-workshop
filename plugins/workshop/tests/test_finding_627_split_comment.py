import isolation  # noqa: F401
import unittest

import test_engine_planning


class SplitComment(unittest.TestCase):
    def test_the_comment_on_a_split_claims_no_chain_that_alone_breaks(self):
        case = test_engine_planning.Prepare("test_a_split_work_item_takes_the_name_of_the_pr_it_builds")
        case.setUp()
        self.addCleanup(case.doCleanups)
        self.addCleanup(case.tearDown)
        case.splitting()
        case.design(case.SPLIT.replace("X-Small (1 Day)", "alone"))  # PR 3 then waits for PR 1, not PR 2
        said = str(case.work_item.reports)
        self.assertIn("Split into one work item per PR", said)
        self.assertNotIn("Each is blocked by the one before", said)


if __name__ == "__main__":
    unittest.main()
