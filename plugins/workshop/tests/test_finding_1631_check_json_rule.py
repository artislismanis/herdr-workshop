"""An agent inside a live check is kept from its check.json: features/second_check.md."""

import isolation  # noqa: F401
import unittest

import test_live_check_inner_runs_writable as inner


class CheckJsonRule(unittest.TestCase):
    def test_check_json_of_a_check_stays_denied(self):
        result = unittest.TestResult()
        inner.InnerRunFolders("test_agents_inside_a_check_can_still_write_the_run_folders_of_the_check").run(result)
        self.assertEqual([said for _, said in (*result.failures, *result.errors)], [])


if __name__ == "__main__":
    unittest.main()
