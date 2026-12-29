"""No rerun of a failed check acts in another Azure DevOps org."""

import isolation  # noqa: F401
import contextlib
import sys
import unittest
from functools import partial
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from workshop import merging  # noqa: E402
from workshop.engine_base import Stop  # noqa: E402
from workshop.features import red_base  # noqa: E402
from workshop.shell import ToolError  # noqa: E402
from workshop.tools import Tools  # noqa: E402
import test_engine_keeping as keeping  # noqa: E402
from fakes import Case, to_draft  # noqa: E402

RED = [{"name": "scan", "state": "FAILURE", "link": "https://dev.azure.com/other/p/_build/results?buildId=1"}]


class OtherReruns(Case):
    writes_notes = True
    at_ci = keeping.WorkItemCi.at_ci

    def start(self, commands=None):
        return self.engine.start("repo", "DE-1", self.root, "main", to_draft("ci"), self.source, commands=commands)

    def setUp(self):
        super().setUp()
        self.run_ = self.at_ci()
        self.calls = []
        self.tools.rerun_checks = partial(Tools.rerun_checks, self.tools)
        self.tools.run_head = partial(Tools.run_head, self.tools)
        patched = mock.patch("workshop.tools.run", lambda *argv, **how: self.calls.append(argv) or "")
        patched.start()
        self.addCleanup(patched.stop)

    def az(self):
        return [call for call in self.calls if call[0] == "az"]

    def test_a_base_that_turned_green_reruns_no_build_of_another_org(self):
        with contextlib.suppress(Stop, ToolError):
            red_base._rerun(self.engine, self.run_, self.root, RED)
        self.assertEqual(self.az(), [])

    def test_a_merge_that_waited_on_the_base_reruns_no_build_of_another_org(self):
        cfg = {"repos": {"repo": {"path": str(self.root)}}}
        with mock.patch.object(merging, "repo_of", lambda cfg, url: ("repo", None)), mock.patch.object(merging, "wait_for", lambda *a: None), contextlib.suppress(Stop, ToolError):
            merging.run_again(self.engine, cfg, self.run_.pr, {"since": 0.0, "branch": "main"}, self.tools.heads[0], RED)
        self.assertEqual(self.az(), [])


if __name__ == "__main__":
    unittest.main()
