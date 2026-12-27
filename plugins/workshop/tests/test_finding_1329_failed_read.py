"""A head already told as one only the person can merge stays quiet where a later read fails."""

import isolation  # noqa: F401
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import test_principal_wait as waits  # noqa: E402  a module, so its tests don't run again here


class FailedRead(waits.Ready):
    def test_a_failed_read_does_not_tell_the_head_again(self):
        self.allow("S-medium")
        self.assertEqual(self.hear(40), [0])
        self.rated = []  # GitHub gives no answer on the labels
        self.assertEqual(self.hear(10), [])


for name in [name for name in dir(waits.Ready) if name.startswith("test_") and name not in vars(FailedRead)]:
    setattr(FailedRead, name, None)


if __name__ == "__main__":
    unittest.main()
