"""A push you never saw stays unapproved where the listing run asks something while the merge waits."""

import isolation  # noqa: F401
import contextlib
import io
import unittest

import test_merge_wait
from test_merge_wait import URL, to_draft
from workshop.engine_base import CI_SETTLE, MERGES
from workshop.merging import merge_listed

UNRELATED = "Ask: Use tabs in the file?\nWhy now: It has both.\nOption 1: Tabs. Short.\nOption 2: Spaces. Long.\nRecommendation: 1, as most lines do.\n"


class PushedWhileItAsks(test_merge_wait.Waits):
    def asks(self, run, text):
        (self.engine.store.files(run) / "ask.md").write_text(text, encoding="utf-8")
        self.tools.statuses[run.step_agent or run.agent] = "idle"
        self.engine.advance(run)
        run = self.engine.store.find(run.key)
        self.assertEqual(run.stands, "wait", run.reason)
        return run

    def test_a_push_while_the_merge_waits_is_never_approved_in_your_name(self):
        approved = []
        with contextlib.redirect_stdout(io.StringIO()):
            run = self.engine.start("repo", "DE-0", self.root, "main", to_draft(), self.source)
            (self.engine.store.files(run) / MERGES).write_text(f"{URL}\n", encoding="utf-8")
            run = self.asks(run, UNRELATED.replace("Use tabs in the file?", "Merge it?"))
            self.tools.approve = lambda url, body: approved.append(self.tools.heads[0])
            merge_listed(self.engine, self.cfg, run)
            self.engine.answer(self.engine.store.find(run.key), "Carry on.")
            self.tools.heads, self.tools.ci_head = ["b2"], "b2"  # someone else pushes, and nothing shows it to you
            self.asks(self.engine.store.find(run.key), UNRELATED)
        self.tick(CI_SETTLE)
        self.assertNotIn("b2", approved + self.merged)


if __name__ == "__main__":
    unittest.main()
