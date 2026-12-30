"""A stopped command leaves a helper behind to kill what's left of it, and no test may leave one running."""

import isolation  # noqa: F401
import subprocess
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import test_records  # noqa: E402
from workshop import tools as workshop_tools  # noqa: E402


class Helpers(unittest.TestCase):
    def test_no_helper_from_the_records_tests_still_runs_after_them(self):
        helpers, real = [], subprocess.Popen

        def popen(argv, *args, **how):
            process = real(argv, *args, **how)
            if workshop_tools.KILL_LATER in argv:
                helpers.append(process)
                self.addCleanup(process.wait)
                self.addCleanup(process.kill)
            return process

        result = unittest.TestResult()
        with mock.patch("subprocess.Popen", popen):
            unittest.defaultTestLoader.loadTestsFromTestCase(test_records.Copy).run(result)  # the only tests there that start a real command
        self.assertEqual(result.errors + result.failures, [])
        self.assertTrue(helpers)
        self.assertEqual([one.args for one in helpers if one.poll() is None], [])


if __name__ == "__main__":
    unittest.main()
