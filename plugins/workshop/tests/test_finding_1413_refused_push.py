"""A commit whose push GitHub refused is never named as a fix on the PR: features/late_findings.md."""

import isolation  # noqa: F401
import unittest
from unittest import mock

from fakes import send_as_shown
from test_late_findings import FIX, OLD, Late
from workshop.shell import ToolError


class RefusedGo(Late):
    def test_the_comment_names_no_commit_that_a_refused_go_left_behind(self):
        self.ends(draft=False)  # the fix waits for your go
        with mock.patch.object(self.tools, "push", side_effect=ToolError("refused")), self.assertRaises(ToolError):
            send_as_shown(self.engine, self.now_())
        self.at_head(OLD)  # you rebase, so the fix has a new commit, and give your go again
        send_as_shown(self.engine, self.now_())
        (text,) = self.look()
        self.assertNotIn(f"Fixed in {FIX[:7]}.", text)


if __name__ == "__main__":
    unittest.main()
