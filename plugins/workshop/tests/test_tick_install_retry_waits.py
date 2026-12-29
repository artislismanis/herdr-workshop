import isolation  # noqa: F401
import contextlib
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from test_tick_install import Ticking  # noqa: E402
from test_updates import GREEN  # noqa: E402
from workshop import updates  # noqa: E402

RED = [{"name": "ci", "state": "FAILURE", "link": ""}]


class RetryWaits(Ticking):
    def test_a_marked_commit_that_turns_red_holds_no_newer_one_up(self):
        cut = self.merge("Cut")
        with mock.patch.object(updates, "doctor_faults", side_effect=KeyboardInterrupt), contextlib.suppress(KeyboardInterrupt):
            self.tick()
        fix = self.merge("Fix")
        self.fake.commit_checks.side_effect = lambda repo, sha: RED if sha == cut else GREEN
        self.tick()
        self.tick()
        self.assertEqual(self.store.read(updates.INSTALLED_STATE).get("commit"), fix)


if __name__ == "__main__":
    unittest.main()
