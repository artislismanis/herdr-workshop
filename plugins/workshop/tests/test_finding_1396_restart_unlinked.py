import isolation  # noqa: F401
import unittest

import test_engine_planning
from workshop import sources
from workshop.engine_base import ToolError


class RestartUnlinked(unittest.TestCase):
    def test_a_restart_links_the_part_a_failed_link_left_bare(self):
        case = test_engine_planning.Prepare("test_a_split_work_item_takes_the_name_of_the_pr_it_builds")
        case.setUp()
        self.addCleanup(case.doCleanups)
        self.addCleanup(case.tearDown)
        case.splitting()
        linked = []

        def add_part(original, blocker, title, body):
            sources.FILED("8")  # the issue exists, its link fails
            raise ToolError("Jira down")

        add, case.work_item.add_part = case.work_item.add_part, add_part
        case.work_item.link_part = lambda original, blocker, part: linked.append(part)
        case.design(case.SPLIT)
        case.work_item.add_part = add
        again = case.engine.start("r", "prep-7", case.root, "main", test_engine_planning.load("large"), case.source, preparing=True, until=2, restart=True)
        case.agree(case.agree(again), "design", case.SPLIT)
        self.assertIn("Split into one work item per PR", case.work_item.reports[-1])
        self.assertIn("8", linked)


if __name__ == "__main__":
    unittest.main()
