import isolation  # noqa: F401
import io
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import test_install_event as under  # noqa: E402
from workshop.features import principal_wait  # noqa: E402


class WaitSeesAListing(unittest.TestCase):
    def test_the_tests_of_the_readers_fail_where_wait_lists_the_install(self):
        real = principal_wait.told_of

        def listing(engine, event, lead=False):
            return f"{event['repo']}/{event['key']} installed" if event["type"] == "installed" else real(engine, event, lead)

        with mock.patch.object(principal_wait, "told_of", listing):
            result = unittest.TextTestRunner(stream=io.StringIO()).run(unittest.defaultTestLoader.loadTestsFromTestCase(under.Reading))
        self.assertGreater(result.testsRun, 0)
        self.assertFalse(result.wasSuccessful(), "`wait` listed the install and each test of the readers still passed")


if __name__ == "__main__":
    unittest.main()
