import isolation  # noqa: F401
import unittest

import test_catch_up as catch


class RefusedMerge(unittest.TestCase):
    setUp, chat, log, run_main, caught = catch.Caught.setUp, catch.Caught.chat, catch.Caught.log, catch.Caught.run_main, catch.Caught.caught

    def test_a_refused_merge_of_the_ticks_own_says_no_approval_of_yours(self):
        self.log("merge_refused", "1", pr=catch.PR, approved="a" * 40, head="b" * 40)  # as the tick logs it with no go
        (found,) = self.caught()["stopped_merges"]
        self.assertNotIn("you approved", found["why"])


if __name__ == "__main__":
    unittest.main()
