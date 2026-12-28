"""During a wait, a red check on the base with no Actions log ends it, as workshop can't read what failed there: features/red_base.md."""
import isolation  # noqa: F401
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from workshop.tools import Tools  # noqa: E402
import test_red_base as red  # noqa: E402

STATUS = "https://ci.test/1"


class StatusOnBase(red.Held):
    def test_a_newer_main_with_a_red_status_that_passes_the_test_ends_the_wait(self):
        fake = self.tools.failed_log
        self.tools.failed_log = lambda pr, link: Tools.failed_log(self.tools, pr, link) if link == STATUS else fake(pr, link)
        run = self.waiting()
        self.base(self.job(2, 22, "workshop (2)", red.pytest_lines(red.OTHER)), self.job(2, 29, "test", red.SUMMED, "every part passed"), red.check("codecov/patch", "FAILURE", STATUS), sha="m2")
        self.assert_went_back(self.later(self.later(run)))


if __name__ == "__main__":
    unittest.main()
