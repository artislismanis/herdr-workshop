import isolation  # noqa: F401
import unittest

import test_catch_up as catch


class LaterAnswer(unittest.TestCase):
    setUp, chat, log, run_main, caught = catch.Caught.setUp, catch.Caught.chat, catch.Caught.log, catch.Caught.run_main, catch.Caught.caught

    def test_your_next_answer_on_a_passed_run_keeps_the_pass_line(self):
        self.log("intervened", "1", what="override", step="ci")
        self.log("overridden", "1", step="ci", note="", by="person", passed_by="person")
        self.log("finished", "1", pr=catch.PR)
        self.log("decided", "1", when=catch.at(5), ask=f"A draft PR waits for your review: {catch.PR}", choice="finish", via="terminal")  # `workshop finish` logs no `intervened`
        self.assertEqual([one["choice"] for one in self.caught()["answered"]], ["pass ci", "finish"])


if __name__ == "__main__":
    unittest.main()
