"""A check in `flaky_checks` reruns no Actions run that isn't on this commit."""

import isolation  # noqa: F401
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import test_engine_keeping as keeping  # noqa: E402
import test_three_checks as three  # noqa: E402
from fakes import Case  # noqa: E402


class FlakyLink(Case):
    writes_notes = True
    at_ci, later = keeping.WorkItemCi.at_ci, keeping.WorkItemCi.later
    start, ready, real_reruns, made, check, rerun_once = (getattr(three.OptionalReruns, name) for name in ("start", "ready", "real_reruns", "made", "check", "rerun_once"))

    def setUp(self):
        super().setUp()
        self.tools.required = ["test"]
        self.calls, self.flaky, self.unread = [], ["e2e"], set()
        self.engine.flaky_for = lambda run: self.flaky

    def test_a_link_that_also_names_another_commits_run_reruns_no_actions_run(self):
        run = self.ready()
        link = three.AZURE.format("own", 3) + "&x=/actions/runs/91/"
        self.assertEqual([call for call in self.rerun_once(run, [self.check("e2e", link)]) if call[0] == "gh"], [])


if __name__ == "__main__":
    unittest.main()
