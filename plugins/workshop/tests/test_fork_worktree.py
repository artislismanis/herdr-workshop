import isolation  # noqa: F401

import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from workshop import shell
from workshop.tools import Tools


class ForkWorktree(unittest.TestCase):
    def calls(self, said, act, code=0):
        """Every command `act` runs, with gh answering `said` and exiting `code`."""
        ran = []

        def fake(argv, cwd, stdin, env, timeout, plain_io=False):
            ran.append(list(argv))
            out = {"gh": said, "wt": '{"path": "/w"}', "git": "theirs\n"}[argv[0]]
            return subprocess.CompletedProcess(argv, code if argv[0] == "gh" else 0, out, "no such PR")

        with mock.patch.object(shell, "_run_bounded", fake):
            act(Tools())
        return ran

    def switch(self, ran):
        return next(argv for argv in ran if argv[0] == "wt")

    def pr(self, said, code=0):
        got = []
        ran = self.calls(said, lambda tools: got.append(tools.pr_worktree(Path("/r"), "7", "main")), code)
        self.assertEqual(got, [(Path("/w"), "theirs")])
        self.assertIn(["gh", "pr", "view", "7", "--json", "isCrossRepository"], ran)
        return self.switch(ran)

    def test_a_fork_gets_no_hooks(self):
        self.assertIn("--no-hooks", self.pr('{"isCrossRepository": true}'))

    def test_a_branch_of_the_repo_gets_its_hooks(self):
        self.assertNotIn("--no-hooks", self.pr('{"isCrossRepository": false}'))

    def test_a_failed_call_gets_no_hooks(self):
        self.assertIn("--no-hooks", self.pr("", code=1))

    def test_a_branch_of_your_own_gets_its_hooks_and_asks_github_nothing(self):
        folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        ran = self.calls("", lambda tools: tools.worktree(folder, "mine", "main"))
        self.assertNotIn("--no-hooks", self.switch(ran))
        self.assertEqual([argv[0] for argv in ran], ["wt"])


if __name__ == "__main__":
    unittest.main()
