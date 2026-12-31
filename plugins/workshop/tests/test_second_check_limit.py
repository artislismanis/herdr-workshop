"""A second check that GitHub's hourly limit refused starts on a later tick: features/github_limit.md."""

import isolation  # noqa: F401
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from workshop.shell import Limited  # noqa: E402
from test_second_check import Checks  # noqa: E402


class Refused(Checks):
    def test_a_check_that_the_limit_refused_starts_on_the_next_tick(self):
        self.delivery()
        with mock.patch("workshop.features.second_check.begin_check", side_effect=Limited("used up")):
            self.tick()
        self.assertEqual(self.checks(), [])
        self.tick()
        self.assertEqual(len(self.checks()), 1)


if __name__ == "__main__":
    unittest.main()
