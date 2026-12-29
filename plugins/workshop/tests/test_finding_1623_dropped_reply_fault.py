"""A run on a PR that is stopped or dropped must not lose the old fault it held back."""

import isolation  # noqa: F401

from unittest import mock

import test_pre_existing_tests as old
from test_pre_existing import finding
from workshop import tick

MERGED = {"state": "MERGED", "isDraft": False, "reviewDecision": "APPROVED", "headRefOid": "", "baseRefName": "main"}


class HeldByARunThatNeverEnds(old.Old):
    MARKED, mark, merge, reply = old.Marked.MARKED, old.Marked.mark, old.Marked.merge, old.Marked.reply

    def test_a_fault_held_on_a_pr_is_drafted_though_that_run_is_stopped_or_dropped(self):
        for way in ("stopped", "dropped"):
            with self.subTest(way):
                self.setUp()
                self.engine.store.write("follow-ups.json", {"since": "2000-01-01T00:00:00Z"})
                self.mark()
                first = self.start().reply()
                self.copy()
                self.review(old.proven(), finding(id="F2", kind="needs you", summary="A redesign"), verdict="NEEDS_YOU")
                self.both()
                self.assertEqual(self.run_.stands, "stop", self.run_.reason)
                if way == "dropped":
                    self.run_ = self.engine.drop(self.run_, "I fixed the threads by hand")
                self.merge(first, by="someone", approved=True)
                with mock.patch.object(self.tools, "pr_state", create=True, return_value=MERGED):
                    tick.check_work_items(self.engine)
                drafts = {"drafts": [old.filing.draft(key, "Keep the last row", size="M", risk="high") for key in ("held:1", "pr-1:held:1")]}
                self.tick(drafts, drafts)
                self.assertEqual(len(self.waiting("old-bug")), 1)
