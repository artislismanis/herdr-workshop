"""A review pane that a reply run opened never keeps the worktree of the delivery: features/leftovers.md."""

import isolation  # noqa: F401
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import test_review_panes as panes_tests  # noqa: E402
from test_engine_dropping import PR  # noqa: E402


class ReplyPane(panes_tests.ReviewPanes):
    locals().update(dict.fromkeys(name for name in dir(panes_tests.ReviewPanes) if name.startswith("test_")))  # those run in their own file

    def test_the_shell_left_in_the_review_pane_of_a_reply_goes_with_the_delivery(self):
        self.delivery(pr=PR)
        reply = self.stopped("8", repo_path=str(self.repo), stands="finished", replying=True, pr=PR, pane="w5:6")
        theirs = self.program("shell"), self.program("claude")
        self.pane("w5:6", *theirs)
        self.opening(reply, ["w5:7"])
        self.engine.review(reply)
        self.pane("w5:7", self.program("shell"))  # you quit hunk, and its shell stays
        self.engine.leave(reply)  # the reply went out, and only its agent's pane closes
        self.assertEqual(self.tools.closed, ["w5:6"])
        del self.tools.herdr["w5:6"]
        self.end(*theirs)
        self.assert_goes(self.left())


if __name__ == "__main__":
    unittest.main()
