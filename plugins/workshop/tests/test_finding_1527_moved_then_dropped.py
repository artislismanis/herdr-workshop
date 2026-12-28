"""A listed PR whose head moved has its `merge_held` event where the listing run ends before the others merge."""

import isolation  # noqa: F401
import unittest
from unittest import mock

import test_merge_wait
from test_merge_wait import check
from workshop.engine_base import CI_SETTLE, MERGE_HEADS, MERGES
from workshop.merging import merge_listed

MOVED, WAITS = "https://github.com/o/r/pull/9", "https://github.com/o/r/pull/10"


class MovedThenDropped(test_merge_wait.Waits):
    def test_the_moved_pr_has_an_event_once_its_listing_run_is_dropped(self):
        draft = {MOVED: False, WAITS: True}
        self.tools.pr_state = lambda url, fresh=False: {"state": "OPEN", "isDraft": draft[url], "baseRefName": "main", "reviewDecision": ""}
        self.tools.checks = lambda url: ("b2" if url == MOVED else "a1", [check("ci", "SUCCESS")])
        self.tools.mark_ready = lambda work, url: draft.update({url: False})
        self.tools.mark_draft = lambda work, url: draft.update({url: True})
        self.tools.approve = lambda url, body: None
        run = self.engine.start("repo", "DE-0", self.root, "main", test_merge_wait.to_draft(), self.source)
        folder = self.engine.store.files(run)
        (folder / MERGES).write_text(f"{MOVED}\n{WAITS}\n", encoding="utf-8")
        (folder / MERGE_HEADS).write_text(f'{{"{MOVED}": "a1", "{WAITS}": "a1"}}', encoding="utf-8")
        self.engine.person = True
        with mock.patch("workshop.basewatch.catch_up", return_value=None):
            merge_listed(self.engine, self.cfg, run)
            run = self.engine.store.find(run.key)
            run.left_as = "dropped"
            self.engine.save(run)
            self.tick(CI_SETTLE)
        self.assertIn(MOVED, [e["pr"] for e in self.engine.store.history() if e["type"] == "merge_held"])


if __name__ == "__main__":
    unittest.main()
