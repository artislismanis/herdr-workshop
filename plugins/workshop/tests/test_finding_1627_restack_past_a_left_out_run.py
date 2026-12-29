"""A restack waits where a run file it can't read can be at work on the PR: docs/reference/run-files.md, "A run file that can't be read"."""

import isolation  # noqa: F401
import contextlib
import unittest

from fakes import Case, to_draft
from workshop.store import Run

URL = "https://github.com/o/r/pull/9"


class RestackPastALeftOutRun(Case):
    def test_a_left_out_reply_on_the_pr_holds_the_push(self):
        self.engine.save(Run("repo", "DE-0", str(self.root), "main", to_draft(), branch="workshop/de-0", pr="https://github.com/o/r/pull/8", stands="finished"))
        run = self.engine.start("repo", "DE-1", self.root, "workshop/de-0", to_draft(), self.source, below="DE-0")
        run.phase, run.unvetted, run.stands, run.pr, run.below_head = "", "", "finished", URL, "abc123"
        self.engine.save(run)
        self.engine.store.save(Run("repo", "reply-9", str(self.root), run.base, to_draft(), branch=run.branch, pr=URL, replying=True, worktree=run.worktree))
        self.engine.store.path("repo", "reply-9").write_text("{", encoding="utf-8")
        self.tools.tips, self.tools.ancestor = {"workshop/de-0": "new"}, False
        with contextlib.suppress(ValueError):
            self.engine.restack(self.engine.store.load("repo", "DE-1"))
        self.assertEqual(getattr(self.tools, "forced", []), [])


if __name__ == "__main__":
    unittest.main()
