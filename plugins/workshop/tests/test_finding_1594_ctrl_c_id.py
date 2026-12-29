"""The Ctrl-C test passes where the parent ignores it: test_doctor_ctrl_c_ignored.py."""

import isolation  # noqa: F401
import unittest

import test_doctor_ctrl_c_ignored as ignored


class CtrlCId(unittest.TestCase):
    def test_the_ctrl_c_test_runs_under_a_parent_that_ignores_it(self):
        result = unittest.TestResult()
        ignored.IgnoredInterrupt("test_the_ctrl_c_test_passes_under_a_parent_that_ignores_sigint").run(result)
        self.assertEqual([said for _, said in (*result.failures, *result.errors)], [])


if __name__ == "__main__":
    unittest.main()
