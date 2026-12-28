import isolation  # noqa: F401

import time
import unittest

from workshop.followups import private_in


class LongWord(unittest.TestCase):
    def test_a_long_word_with_no_at_sign_is_checked_fast(self):
        """The time grows with the square of the length where each letter starts a new try."""
        started = time.process_time()
        self.assertEqual(private_in(["a" * 40_000]), "")
        self.assertLess(time.process_time() - started, 1)
        self.assertEqual(private_in(["a" * 40_000 + "@b.example"]), "an email address")
