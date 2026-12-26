import isolation  # noqa: F401
import time
import unittest

import test_page


class AnalysisLine(unittest.TestCase):
    def test_a_line_goes_once_its_analysis_ends_and_closes_the_work_item(self):
        world = test_page.Page()
        world.setUp()
        self.addCleanup(world.doCleanups)
        run = world.save("1", pipeline="analysis")
        world.backlog({"key": "1"})
        world.run_main("page", "add", "now", "r/1 read the report")
        run.stands = "finished"
        run.conclude("done")  # as an analysis ends, once its report is posted and the work item closed
        world.store.save(run)
        world.backlog(polled=time.time() + 60)
        self.assertNotIn("r/1 read the report", world.tick())


if __name__ == "__main__":
    unittest.main()
