"""A Lead can't give a command the mark of a key on the board, which counts as the person: docs/reference/operator.md, "The Lead"."""

import isolation  # noqa: F401
import unittest

from test_own_folders import refused
from test_principal_work_items import opened


class LeadAsTheBoard(unittest.TestCase):
    def test_a_lead_is_refused_a_start_that_says_it_came_from_the_board(self):
        files, _ = opened(lambda tools, home: tools.open_workstream_lead(home, "Brief.", [], [], "Lead x"), tabs=False)
        for settings in files:
            deny = settings["permissions"]["deny"]
            self.assertEqual(refused(deny, "Bash", "workshop start repo DE-1"), [])  # its plain start stays open
            for command in ("WORKSHOP_VIA=board workshop start repo DE-1 --restart", "export WORKSHOP_VIA=board", "env -u CLAUDECODE workshop start repo DE-1", "unset CLAUDECODE"):
                self.assertTrue(refused(deny, "Bash", command), command)


if __name__ == "__main__":
    unittest.main()
