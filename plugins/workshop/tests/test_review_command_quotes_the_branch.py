"""The line workshop types to open a review names the branch and runs nothing in it."""

import isolation  # noqa: F401
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from workshop.tools import Tools  # noqa: E402


class ReviewCommand(unittest.TestCase):
    def typed(self, branch):
        """The line that goes to the shell of the new pane for this branch."""
        lines, up = [], []

        def run(*argv, **_):
            self.assertEqual(argv[:3], ("herdr", "pane", "run"))
            lines.append(argv[-1])
            up.append(True)

        tools = Tools()
        tools.split, tools.review_open = lambda pane, path: "w5:4", lambda work: bool(up)
        with mock.patch("workshop.tools.run", run), mock.patch("workshop.tools.run_json", lambda *a, **k: {"review": {"files": []}}):
            tools.open_review("w5:1", Path("/w"), f"origin/{branch}", True)
        return lines[0]

    def test_a_branch_with_shell_marks_reaches_hunk_whole(self):
        for branch in ("workshop/7", "fix$(touch${IFS}ran)", "fix;touch${IFS}ran", "fix`touch${IFS}ran`"):
            with self.subTest(branch):
                self.assertEqual(subprocess.run(["git", "check-ref-format", "--branch", branch], capture_output=True).returncode, 0)
                root = Path(tempfile.mkdtemp())
                (root / "hunk").write_text('#!/bin/sh\nprintf "%s\\n" "$@" > said\n', encoding="utf-8")
                (root / "hunk").chmod(0o755)
                subprocess.run(["bash", "-c", self.typed(branch)], cwd=root, env={"PATH": f"{root}:{os.environ['PATH']}"}, capture_output=True)
                self.assertFalse((root / "ran").exists(), "the name of the branch ran as a command")
                self.assertEqual((root / "said").read_text(encoding="utf-8").splitlines(), ["diff", f"origin/{branch}"])


if __name__ == "__main__":
    unittest.main()
