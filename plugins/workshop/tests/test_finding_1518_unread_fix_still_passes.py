import isolation  # noqa: F401

import io
import unittest

import test_unread_fix


class UnreadFixStillPasses(unittest.TestCase):
    """The test empties the log in place and logs again, within one second."""

    def test_the_unread_fix_test_passes(self):
        inner = test_unread_fix.Tick("test_it_merges_only_where_no_agents_fix_is_unread")
        result = unittest.TextTestRunner(stream=io.StringIO()).run(inner)
        self.assertEqual((result.testsRun, len(result.failures), len(result.errors)), (1, 0, 0))


if __name__ == "__main__":
    unittest.main()
