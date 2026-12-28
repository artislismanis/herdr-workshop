"""A `SAFE` report with a blocking finding in an odd heading never goes back for its layout: features/second_check.md."""

import isolation  # noqa: F401
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from test_second_check import Checks  # noqa: E402

REPORT = "## Findings\n\n{}\n\n## Not tested\n\nNothing.\n\nVERDICT: SAFE\n"


class OddBlocking(Checks):
    def test_a_safe_with_a_blocking_finding_in_an_odd_heading_never_goes_back(self):
        for finding in ("### F1 (a.py) blocking: x", "### F1 `a.py:2` blocking: x", "### F1 (a.py, line 2) blocking: x"):
            with self.subTest(finding):
                self.setUp()
                check = self.checked(REPORT.format(finding))
                self.assertEqual(check.stands, "stop")
                self.assertEqual(self.kinds("layout_mend"), [])


if __name__ == "__main__":
    unittest.main()
