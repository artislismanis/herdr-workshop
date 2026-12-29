"""A hold and its end leave the age of a run as it was: `boardview.moved_at`."""

import isolation  # noqa: F401
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from fakes import Case  # noqa: E402
from workshop.boardview import moved_at  # noqa: E402
from workshop.features import hold  # noqa: E402


class Age(Case):
    def age(self, run):
        return moved_at(self.engine.store.history())[(run.repo, run.key)]

    def test_a_hold_and_its_end_leave_the_age_of_a_run(self):
        with mock.patch("workshop.store.now", return_value="2026-01-01T00:00:00Z"):
            run = self.stop_gone(self.start())
        for argv in (["hold", run.key, "Design is open"], ["hold", "off", run.key]):
            with self.subTest(argv[1]):
                hold.hold(self.engine, argv)
                self.assertEqual(self.age(run), "2026-01-01T00:00:00Z")


if __name__ == "__main__":
    unittest.main()
