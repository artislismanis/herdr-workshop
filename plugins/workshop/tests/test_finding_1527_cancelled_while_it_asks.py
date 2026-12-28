"""A merge you cancel stays cancelled where its run already asks you something else."""

import isolation  # noqa: F401
import contextlib
import io
import unittest

import test_merge_wait
from test_merge_wait import check
from workshop.engine_base import MERGES
from workshop.merging import cancel, merge_listed
from workshop.stopcards import cards

WAITS, CANCELLED = "https://github.com/o/r/pull/9", "https://github.com/o/r/pull/10"
LISTED = "Ask: Merge these?\nWhy now: They are ready.\nOption 1: Merge them. Fast.\nOption 2: Wait. Slow.\nRecommendation: 1, as both passed.\n"
UNRELATED = (
    "Ask: Use tabs in the file?\nWhy now: It has both.\nOption 1: Tabs. Short.\nOption 2: Spaces. Long.\nRecommendation: 1, as most lines do.\n\n"
    "Ask: Keep the old name?\nWhy now: Two pages use it.\nOption 1: Keep it. Safe.\nOption 2: Change it. Clear.\nRecommendation: 1, as links hold.\n"
)


class CancelledWhileItAsks(test_merge_wait.Waits):
    def asks(self, run, text):
        (self.engine.store.files(run) / "ask.md").write_text(text, encoding="utf-8")
        self.tools.statuses[run.step_agent or run.agent] = "idle"
        self.engine.advance(run)
        run = self.engine.store.find(run.key)
        self.assertEqual(run.stands, "wait", run.reason)
        return run

    def test_agree_to_the_question_already_open_never_merges_the_pr_you_cancelled(self):
        draft, merged = {WAITS: True, CANCELLED: True}, []
        self.tools.pr_state = lambda url, fresh=False: {"state": "MERGED" if url in merged else "OPEN", "isDraft": draft[url], "baseRefName": "main", "reviewDecision": ""}
        self.tools.checks = lambda url: ("a1", [check("ci", "SUCCESS")])
        self.tools.mark_ready = lambda work, url: draft.update({url: False})
        self.tools.mark_draft = lambda work, url: draft.update({url: True})
        self.tools.approve = lambda url, body: None
        self.tools.merge = lambda url, admin, sha: merged.append(url)
        self.engine.person = True
        with contextlib.redirect_stdout(io.StringIO()):
            run = self.engine.start("repo", "DE-0", self.root, "main", test_merge_wait.to_draft(), self.source)
            (self.engine.store.files(run) / MERGES).write_text(f"{WAITS}\n{CANCELLED}\n", encoding="utf-8")
            run = self.asks(run, LISTED)
            merge_listed(self.engine, self.cfg, run)
            self.engine.answer(self.engine.store.find(run.key), "Carry on.")
            run = self.asks(self.engine.store.find(run.key), UNRELATED)
            cancel(self.engine, self.cfg, CANCELLED)  # after the question, so no later stop has cleared its commit
            run = self.engine.store.find(run.key)
            draft[CANCELLED] = False
            agree = [command for card in cards(self.engine, run) for label, command, *_ in card.options if label == "Agree"]
            if "merge-listed" in agree:
                merge_listed(self.engine, self.cfg, run)
        self.assertNotIn(CANCELLED, merged)


if __name__ == "__main__":
    unittest.main()
