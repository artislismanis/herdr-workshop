"""A commit stays where a log holds it only as the commit an entry moved from."""

import isolation  # noqa: F401
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import test_leftovers as base  # noqa: E402
from test_leftovers import PR, git  # noqa: E402


class OnlyTheEntryThatLeftIt(base.World):
    def setUp(self):
        super().setUp()
        self.source.is_closed = False

    def lost(self, commit):
        return git(self.repo, "rev-list", commit, "--not", "--all", "--reflog")

    def test_the_merge_keeps_a_commit_whose_own_entry_ran_out(self):
        head = git(self.work, "rev-parse", "HEAD")
        lone = self.commit("reset away")
        git(self.work, "reset", "-q", "--hard", head)
        logs = Path(git(self.work, "rev-parse", "--absolute-git-dir")) / "logs" / "HEAD", self.repo / ".git" / "logs" / "refs" / "heads" / "workshop" / "7"
        for log in logs:  # as git leaves them once the entry of the commit is too old and that of the reset isn't
            log.write_text("".join(line for line in log.read_text().splitlines(keepends=True) if line.split()[1] != lone))
            self.assertIn(lone, log.read_text())
        self.assertEqual(self.lost(lone), "")  # git still holds it before the merge
        self.tools.pr = {"state": "MERGED", "isDraft": False, "reviewDecision": "APPROVED", "headRefOid": head, "baseRefName": "main", "mergeCommit": {"oid": head}, "body": ""}
        self.engine.land(self.stopped(repo_path=str(self.repo), pr=PR, stands="finished"))
        self.assertEqual(self.lost(lone), "")


if __name__ == "__main__":
    unittest.main()
