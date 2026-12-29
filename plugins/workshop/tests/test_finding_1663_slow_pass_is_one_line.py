import isolation  # noqa: F401
import unittest

import test_catch_up as catch


class SlowPass(unittest.TestCase):
    setUp, chat, log, run_main, caught = catch.Caught.setUp, catch.Caught.chat, catch.Caught.log, catch.Caught.run_main, catch.Caught.caught

    def test_a_pass_by_decide_that_runs_over_a_minute_is_one_line(self):
        self.log("intervened", "1", when=catch.at(1), what="override", step="plan")
        self.log("overridden", "1", when=catch.at(1), step="plan", note="", by="person", passed_by="person")
        self.log("step", "1", when=catch.at(2), step="approve", state="running")
        self.log("decided", "1", when=catch.at(3), ask="The plan step failed. Carry on?", choice="override", via="chat")
        self.assertEqual(len(self.caught()["answered"]), 1, self.caught()["answered"])


if __name__ == "__main__":
    unittest.main()
