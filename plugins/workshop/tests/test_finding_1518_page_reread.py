import isolation  # noqa: F401

import io
import unittest
from unittest import mock

import test_page
from workshop import store as stores


class PageReread(unittest.TestCase):
    """A write that reads the whole log at each ask is slow, so the page test of it must fail."""

    def test_a_write_that_rereads_the_log_fails_the_page_test(self):
        inner = test_page.Page("test_a_write_reads_the_log_once_however_long_the_queue")
        with mock.patch.object(stores.Store, "history", lambda store: stores.Log(store.root / "events.jsonl").read()):
            result = unittest.TextTestRunner(stream=io.StringIO()).run(inner)
        self.assertEqual((result.testsRun, len(result.failures) + len(result.errors)), (1, 1))


if __name__ == "__main__":
    unittest.main()
