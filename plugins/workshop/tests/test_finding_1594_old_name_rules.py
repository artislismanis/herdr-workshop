"""Both names of a command stay refused to agents, under the size limit: features/second_check.md."""

import isolation  # noqa: F401
import unittest

import test_check_folder_rules as rules
from workshop import command_list, tools


class OldNameRules(unittest.TestCase):
    def test_both_names_are_refused_and_the_rules_stay_under_the_limit(self):
        for name in ("merge-soon", *command_list.OLD_NAMES):
            with self.subTest(name):
                self.assertTrue(tools.refuses_words([name]))
        result = unittest.TestResult()
        rules.Folders("test_a_checker_inside_a_live_check_stays_under_the_limit").run(result)
        self.assertEqual([said for _, said in (*result.failures, *result.errors)], [])


if __name__ == "__main__":
    unittest.main()
