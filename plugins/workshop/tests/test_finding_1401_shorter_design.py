import isolation  # noqa: F401
import re
import unittest

import test_engine_planning
from workshop import sources
from workshop.engine_base import ToolError


class ShorterDesign(unittest.TestCase):
    def test_a_shorter_design_does_not_drop_a_bare_part_in_silence(self):
        case = test_engine_planning.Prepare("test_a_split_work_item_takes_the_name_of_the_pr_it_builds")
        case.setUp()
        self.addCleanup(case.doCleanups)
        case.splitting()
        filed, linked = [], []

        def add_part(original, blocker, title, body):
            key = str(8 + len(filed))
            filed.append(key)
            sources.FILED(key)
            if key == "9":
                raise ToolError("Jira down")
            linked.append(key)
            return key

        case.work_item.add_part = add_part
        case.work_item.link_part = lambda original, blocker, part: linked.append(part)
        case.design(case.SPLIT)
        again = case.engine.start("r", "prep-7", case.root, "main", test_engine_planning.load("large"), case.source, preparing=True, until=2, restart=True)
        case.agree(case.agree(again), "design", case.SPLIT.replace("PR: Explain the policy\n", ""))
        report = case.work_item.reports[-1]
        self.assertIn("Split into one work item per PR", report)
        self.assertTrue("9" in linked or re.search(r"\b9\b", report), f"9 got no link and the comment leaves it out: {report}")


if __name__ == "__main__":
    unittest.main()
