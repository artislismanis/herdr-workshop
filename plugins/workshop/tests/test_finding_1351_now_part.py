import isolation  # noqa: F401
import time
import unittest

import test_page


class NowPart(unittest.TestCase):
    def test_now_has_a_prepare_run_and_a_run_that_waits_on_a_time(self):
        world = test_page.Page()
        world.setUp()
        self.addCleanup(world.doCleanups)
        world.save("prep-4", "medium", preparing=True)
        world.save("5", at="ci", pr=test_page.PR, wake_at=time.time() + 600)
        world.run_main("page")
        found = world.part("Now")
        self.assertIn("r/4", found)
        self.assertIn("r/5", found)


if __name__ == "__main__":
    unittest.main()
