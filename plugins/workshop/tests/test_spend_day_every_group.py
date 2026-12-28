"""Taking the group off any step logged as `spent` fails the group test, `size` and `risk` included."""

import isolation  # noqa: F401
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import test_spend_day  # noqa: E402

from workshop.features import spend_day  # noqa: E402


class EveryGroup(unittest.TestCase):
    def test_size_or_risk_with_no_group_is_found(self):
        for step in ("size", "risk"):
            left = {name: group for name, group in spend_day.GROUP_OF.items() if name != step}
            with self.subTest(step=step):
                self.assertEqual(test_spend_day.Groups().missing(left), {step})
