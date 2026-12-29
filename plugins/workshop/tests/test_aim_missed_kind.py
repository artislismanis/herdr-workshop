"""The guard on stop reasons can read the stop for a missed aim: features/release_steps.md."""

import isolation  # noqa: F401
import unittest

import test_stop_kinds
from workshop.learn import _kind


class AimMissed(unittest.TestCase):
    def test_each_stop_of_the_release_steps_has_a_kind(self):
        found = [(where, text) for where, text in test_stop_kinds.reasons() if where.startswith("release_steps.py:")]
        self.assertTrue(found)
        self.assertEqual([(where, text) for where, text in found if _kind(text) == "other"], [])


if __name__ == "__main__":
    unittest.main()
