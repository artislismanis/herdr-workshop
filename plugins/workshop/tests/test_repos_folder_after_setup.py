"""A repos folder that a test names holds when the test calls setUp again."""

import isolation  # noqa: F401
import io
import unittest

import test_diff_rules


class ReposFolderAfterASecondSetUp(unittest.TestCase):
    def test_the_rules_in_a_folder_the_test_named_are_still_read(self):
        inner = test_diff_rules.Rules("test_your_own_rules_add_to_those_of_the_repo")
        result = unittest.TextTestRunner(stream=io.StringIO()).run(inner)
        self.assertEqual((result.testsRun, [trace for _, trace in result.failures + result.errors]), (1, []))


if __name__ == "__main__":
    unittest.main()
