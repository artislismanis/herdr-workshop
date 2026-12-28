"""The spend of a fresh read counts in a named group, not in `other`."""

import isolation  # noqa: F401
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from workshop.features import spend_day  # noqa: E402


class FreshReadGroup(unittest.TestCase):
    def test_the_read_has_a_group(self):
        self.assertNotEqual(spend_day.group_of("fresh-read"), "other")


if __name__ == "__main__":
    unittest.main()
