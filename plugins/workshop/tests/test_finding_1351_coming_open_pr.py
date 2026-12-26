import isolation  # noqa: F401
import unittest

import test_page


class ComingOpenPr(unittest.TestCase):
    def test_a_high_risk_pr_out_for_review_is_coming_to_you(self):
        world = test_page.Page()
        world.setUp()
        self.addCleanup(world.doCleanups)
        world.save("1", stands="finished", cell="S-high", pr=test_page.PR, opened=True)
        world.board(prs=[world.merge(move="others", state="needs review")])
        world.run_main("page")
        self.assertIn("r/1: ", world.part("Coming to you"))


if __name__ == "__main__":
    unittest.main()
