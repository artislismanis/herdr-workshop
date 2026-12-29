"""A release line as long as a PR body is judged in under a second."""

import isolation  # noqa: F401
import sys
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from workshop.engine_after_merge import _steps_by_heading  # noqa: E402


class LongLine(unittest.TestCase):
    def test_a_long_line_is_judged_in_under_a_second(self):
        for line in ("- " * 8_000 + "x", "<!--" * 8_000):
            with self.subTest(line[:8]):
                took = []
                for _ in range(3):  # the best of three, as a busy machine slows one
                    start = time.perf_counter()
                    self.assertEqual(_steps_by_heading([[line]]), [line])
                    took.append(time.perf_counter() - start)
                    if took[-1] < 1:
                        break
                self.assertLess(min(took), 1)


if __name__ == "__main__":
    unittest.main()
