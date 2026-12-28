"""The tests that read each stop from the source can read the stop of the fresh read."""

import isolation  # noqa: F401
import unittest

import test_stop_figures as figures
import test_stop_kinds as kinds
from workshop.learn import _kind


class FreshReadStop(unittest.TestCase):
    def test_the_source_checks_know_the_stop_of_the_fresh_read(self):
        with self.subTest("its reason is read from the source and has a kind"):
            found = [text for where, text in kinds.reasons() if where.startswith("fresh_read.py:")]
            self.assertTrue(found)
            self.assertEqual([text for text in found if _kind(text) == "other"], [])
        with self.subTest("each code lands in its group"):
            figures.NewWording("test_a_stop_lands_in_the_group_of_its_code").debug()


if __name__ == "__main__":
    unittest.main()
