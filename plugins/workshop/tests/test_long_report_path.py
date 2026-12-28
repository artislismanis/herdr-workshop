import isolation  # noqa: F401
import contextlib
import sys
import unittest
from pathlib import Path
from unittest import mock

TESTS = Path(__file__).resolve().parent
sys.path.insert(0, str(TESTS))

import test_pre_existing  # noqa: E402


class TestsFolderLeadsThePath(unittest.TestCase):
    def test_a_long_report_is_still_read(self):
        result = unittest.TestResult()
        with contextlib.chdir(TESTS.parents[2]), mock.patch.object(sys, "path", [str(TESTS), str(TESTS), *sys.path]):
            test_pre_existing.Places("test_a_long_report_is_read_in_one_pass").run(result)
        self.assertEqual((result.testsRun, result.errors, result.failures), (1, [], []))
