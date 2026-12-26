import isolation  # noqa: F401
import contextlib
import io
import threading
import unittest
from unittest import mock

import test_page
from workshop.features import page


@contextlib.contextmanager
def unlocked(engine):
    yield


class LockTest(unittest.TestCase):
    def test_the_test_of_the_page_lock_fails_with_no_lock(self):
        one = test_page.Page("test_a_line_added_while_the_tick_writes_is_not_lost")
        with mock.patch.object(page, "locked", unlocked), mock.patch.object(threading, "excepthook", lambda args: None):
            result = unittest.TextTestRunner(stream=io.StringIO()).run(one)
        self.assertFalse(result.wasSuccessful(), "it passes with the lock taken out")


if __name__ == "__main__":
    unittest.main()
