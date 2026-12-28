"""A new go by hand reaches a PR that waits, once the other PR in the list has merged."""

import isolation  # noqa: F401
import contextlib
import io
import unittest
from unittest import mock

import test_merge_wait
from test_merge_wait import URL, check, to_draft
from workshop.engine_base import MERGE_HEADS, MERGES
from workshop.merging import merge_listed
from workshop.stopcards import listed_heads

FIRST = "https://github.com/o/r/pull/10"
UNRELATED = "Ask: Use tabs in the file?\nWhy now: It has both.\nOption 1: Tabs. Short.\nOption 2: Spaces. Long.\nRecommendation: 1, as most lines do.\n"


class MergedPrHidesOneThatWaits(test_merge_wait.Waits):
    def renewed(self, asks):
        draft, state, base, went_in = {URL: True, FIRST: False}, {URL: "OPEN", FIRST: "OPEN"}, {URL: "main", FIRST: "main"}, []
        self.tools.pr_state = lambda url, fresh=False: {"state": state[url], "isDraft": draft[url], "baseRefName": base[url], "reviewDecision": ""}
        self.tools.checks = lambda url: ("a1", [check("ci", "SUCCESS")])
        self.tools.mark_ready = lambda work, url: draft.update({url: False})
        self.tools.approve = lambda url, body: None
        self.tools.merge = lambda url, admin, sha: (went_in.append(url), state.update({url: "MERGED"}))
        with contextlib.redirect_stdout(io.StringIO()), mock.patch("workshop.basewatch.catch_up", return_value=None):
            run = self.engine.start("repo", "DE-0", self.root, "main", to_draft(), self.source)
            folder = self.engine.store.files(run)
            (folder / MERGES).write_text(f"{FIRST}\n{URL}\n", encoding="utf-8")
            (folder / MERGE_HEADS).write_text(f'{{"{FIRST}": "a1", "{URL}": "a1"}}', encoding="utf-8")
            answer, self.engine.answer = self.engine.answer, mock.Mock()
            merge_listed(self.engine, self.cfg, run)
            self.assertEqual((went_in, self.saved() is not None), ([FIRST], True))
            if asks:
                (folder / "ask.md").write_text(UNRELATED, encoding="utf-8")
                self.tools.statuses[run.step_agent or run.agent] = "idle"
                self.engine.advance(self.engine.store.find(run.key))
                self.assertEqual(self.engine.store.find(run.key).stands, "wait")
            base[URL] = "release"
            merge_listed(self.engine, self.cfg, self.engine.store.find(run.key))  # your new go, for the new base
        self.assertEqual(self.saved()["target"]["onto"], "release")
        self.assertNotIn("#10 at a1", listed_heads(self.engine, self.engine.store.find(run.key)))  # it has merged

    def test_a_go_by_hand_renews_the_pr_that_waits_after_the_other_merged(self):
        self.renewed(asks=False)

    def test_it_does_so_too_once_the_run_has_asked_something_else(self):
        self.renewed(asks=True)


if __name__ == "__main__":
    unittest.main()
