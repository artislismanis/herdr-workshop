"""Each place of the fresh read that holds saved words is in a list of test_saved_words.py."""

import isolation  # noqa: F401
import unittest

import test_saved_words as words


class FreshRead(unittest.TestCase):
    def test_each_place_that_holds_saved_words_is_listed(self):
        known = {*words.WRITES, *words.NEEDS_NONE, *(row[0] for row in (*words.READS, *words.UNMARKED))}
        missing = sorted(place for place, node in words.places() if place.startswith("features/fresh_read.py:") and words.holds_words(node) and place not in known)
        self.assertEqual(missing, [], "these hold saved words, and test_saved_words.py lists none of them")


if __name__ == "__main__":
    unittest.main()
