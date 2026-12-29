"""A checker inside a live check gets settings auto mode takes: features/second_check.md."""

import isolation  # noqa: F401
import unittest

import test_check_folder_rules as rules


class RuleSize(unittest.TestCase):
    def test_a_checker_inside_a_live_check_stays_under_the_limit(self):
        result = unittest.TestResult()
        rules.Folders("test_a_checker_inside_a_live_check_stays_under_the_limit").run(result)
        self.assertEqual([said for _, said in (*result.failures, *result.errors)], [])


if __name__ == "__main__":
    unittest.main()
