"""`status` only reads, so it leaves an empty state folder empty: features/status.md."""

import isolation  # noqa: F401
import unittest

from test_features import writes


class StatusReads(unittest.TestCase):
    def test_status_leaves_no_file_in_an_empty_state_folder(self):
        self.assertFalse(writes("status"))


if __name__ == "__main__":
    unittest.main()
