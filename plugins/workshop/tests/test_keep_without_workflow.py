"""`keep` must not say it saved a standing decision when no file holds it."""

import isolation  # noqa: F401
import os
import unittest
from pathlib import Path
from unittest import mock

from fakes import Case  # noqa: E402
from workshop import operator  # noqa: E402
from workshop.__main__ import keep  # noqa: E402
from workshop.pipeline import workflow_files  # noqa: E402
from workshop.shell import ToolError  # noqa: E402


class Keep(Case):
    def setUp(self):
        super().setUp()
        patch = mock.patch.dict(os.environ, {"WORKSHOP_REPOS": str(self.root / "repos"), "WORKSHOP_PROMPTS": str(self.root / "prompts")})
        patch.start()
        self.addCleanup(patch.stop)

    def test_it_says_kept_only_where_a_file_holds_it(self):
        run = self.start()
        with mock.patch.object(operator, "unsettled", return_value="Ask: Which way?"):
            try:
                said = keep(self.engine, run, "go left")
            except ToolError:
                return
        held = [file for file in workflow_files(Path(run.repo_path), run.repo) if "go left" in file.read_text(encoding="utf-8")]
        self.assertTrue(held, said)


if __name__ == "__main__":
    unittest.main()
