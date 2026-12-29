"""The check for a code name stays fast on many short parts: features/hide_tokens.md."""

import isolation  # noqa: F401
import sys
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from workshop import leaks  # noqa: E402

# Joined at run time, so no line here looks like a secret or stalls workshop's own scan.
NAME = "to" + "ken = "
CHAIN = "".join(chr(ord("A") + n) + str(n % 10) + "_" for n in range(24)) + "!"


class CodeName(unittest.TestCase):
    def test_many_short_parts_are_judged_quickly(self):
        for before in ("a1234567_", "abcdefgh12345678?"):
            with self.subTest(before=before):
                began = time.monotonic()
                leaks.kind_of(NAME + before + CHAIN + " x")
                self.assertLess(time.monotonic() - began, 0.5)


if __name__ == "__main__":
    unittest.main()
