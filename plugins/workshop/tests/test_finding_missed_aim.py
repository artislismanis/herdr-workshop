"""A pass by hand of a measure step must not leave its run working with no step: features/release_steps.md."""

import isolation  # noqa: F401
import contextlib
import unittest

import test_measure_steps as measure_tests


class Passed(unittest.TestCase):
    URL = measure_tests.Measuring.URL
    delivered, merged = measure_tests.Measuring.delivered, measure_tests.Measuring.merged
    setUp, land, look, figure = measure_tests.Measuring.setUp, measure_tests.Measuring.land, measure_tests.Measuring.look, measure_tests.Measuring.figure

    def test_a_pass_by_hand_leaves_no_run_working_with_no_step(self):
        for missed in (False, True):
            with self.subTest(missed=missed):
                self.setUp()
                run = self.look(self.land(), "READY")
                if missed:
                    run = self.figure("30 errors", "missed")
                with contextlib.suppress(KeyError):  # a fix may refuse the pass instead
                    self.engine.accept(run, "fine by me")
                run = self.engine.store.load("r", "7")
                self.assertFalse(run.stands == "working" and run.current is None, "working with no step, and nothing can end it")


if __name__ == "__main__":
    unittest.main()
