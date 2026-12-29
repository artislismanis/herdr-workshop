"""No guard opens because a run file can't be read: docs/reference/run-files.md, "A run file that can't be read"."""

import isolation  # noqa: F401
import contextlib
import io
import json
import unittest
from unittest import mock

import test_live_check
import test_workstream_lead
from fakes import Case, to_draft
from test_land import GREEN, URL
from test_shared_holds import LOWER, Holds
from workshop import livecheck
from workshop.engine_base import DROPPED, MERGE_HEADS, MERGES, MERGING, SETTINGS, Stop, left_out_on
from workshop.features import rate
from workshop.merging import cancel, finish_merges, refused_to, tell_run
from workshop.shell import ToolError
from workshop.store import Run
from workshop.tick import advance_all, start_reviews
from workshop.tools import protected_edits


class Broken:
    """A run file cut off, then put back."""

    def cut(self, key, repo="repo"):
        path = self.engine.store.path(repo, key)
        self.whole = path.read_bytes()
        path.write_text("{", encoding="utf-8")
        return path

    def mend(self, path):
        path.write_bytes(self.whole)


class Merges(Broken, Holds):
    def on_an_earlier_name(self):
        self.other("DE-9", repo="old", pr=URL)
        self.engine.store.note("old", "DE-9", "step", step="open-pr", state="done", pr=URL)
        return "DE-9", "old"

    def on_the_branch(self):
        self.other("DE-9", pr=LOWER)
        self.engine.store.note("repo", "DE-9", "step", step="open-pr", state="done", pr=LOWER)
        return "DE-9", "repo"

    def at_a_gate(self):
        self.gate("Is DE-1 safe to merge?")
        return "DE-7", "repo"

    def at_a_planning_gate(self):
        self.gate("Is DE-1 safe to merge?", key="prep-DE-7")
        return "prep-DE-7", "repo"

    def test_whatever_run_is_left_out_the_tick_and_the_principal_merge_nothing(self):
        for put in (self.on_an_earlier_name, self.on_the_branch, self.at_a_gate, self.at_a_planning_gate):
            with self.subTest(put.__name__):
                self.doCleanups()
                self.setUp()
                path = self.cut(*put())
                self.assertEqual(self.ticked(), [])
                with self.assertRaisesRegex(ToolError, str(path)):
                    self.principal()
                self.assertIn(str(path), refused_to(self.engine, self.cfg(), URL, person=False))
                self.assertEqual((self.merged, self.tools.pr["isDraft"]), ([], True))

    def test_your_own_go_still_merges_a_pr_that_is_plainly_of_another_run(self):
        self.cut(*self.on_the_branch())
        self.person()
        self.assertEqual(self.merged, [(URL, "a1")])

    def test_your_own_go_is_refused_where_the_run_was_on_the_pr_under_another_name_of_the_repo(self):
        path = self.cut(*self.on_an_earlier_name())
        with self.assertRaisesRegex(ToolError, str(path)):
            self.person()
        self.assertEqual(self.merged, [])

    def test_your_own_go_is_refused_where_the_run_is_on_a_layer_that_lands_too(self):
        path = self.cut(*self.on_the_branch())
        self.tools.below, self.tools.stacked = (LOWER,), True
        with self.assertRaisesRegex(ToolError, f"{path}.*{LOWER}"):
            self.person()
        self.assertEqual(self.merged, [])

    def test_a_run_of_another_repo_with_no_link_to_the_pr_is_not_on_it(self):
        self.other("DE-9", repo="else", pr=LOWER)
        self.cut("DE-9", "else")
        self.assertEqual([left_out_on(self.engine.store, "repo", url) for url in (URL, "")], [[], []])

    def test_a_saved_merge_of_the_principal_waits_for_the_file_and_then_goes_in(self):
        self.engine.store.write(MERGING, {URL: {"approved": "a1", "from": "a1", "base": "b1", "branch": "main", "checks": ["ci"], "since": self.now, "rounds": 0, "run": "", "ready": True, "no_go": True}})
        self.ready()
        self.tools.closes = lambda url: {"DE-1": self.labels}
        path = self.cut("DE-1")
        self.waited()
        self.assertEqual((self.merged, list(self.engine.store.read(MERGING))), ([], [URL]))
        self.mend(path)
        self.waited()
        self.assertEqual(self.merged, [(URL, "a1")])


class Lists(Broken, Holds):
    """A PR that a run listed, while the file of that run can't be read."""

    def setUp(self):
        super().setUp()
        self.ready()
        listing = self.other("DE-5", stands="wait", pr="")
        self.folder = self.engine.store.files(listing)
        (self.folder / MERGES).write_text(f"{URL}\n", encoding="utf-8")
        (self.folder / MERGE_HEADS).write_text(json.dumps({URL: "a1"}), encoding="utf-8")
        self.engine.store.write(MERGING, {URL: {"approved": "a1", "from": "a1", "base": "b1", "branch": "main", "checks": ["ci"], "since": self.now, "rounds": 0, "run": "repo/DE-5", "ready": True}})
        self.engine.answer = mock.Mock()
        self.path = self.cut("DE-5")

    def look(self):
        with contextlib.redirect_stdout(io.StringIO()):
            self.waited()

    def test_the_saved_go_waits_and_ends_as_usual_once_the_file_is_mended(self):
        self.tools.ci = [{"name": "ci", "state": "FAILURE", "link": ""}]
        self.look()
        self.assertEqual((list(self.engine.store.read(MERGING)), self.engine.answer.call_count), ([URL], 0))
        self.mend(self.path)
        self.look()
        self.assertEqual((self.engine.store.read(MERGING), self.merged), ({}, []))
        self.assertIn("Not merged", self.engine.answer.call_args.args[1])

    def test_the_run_hears_of_a_cancel_once_and_no_notice_stays(self):
        cancel(self.engine, self.cfg(), URL)
        self.look()
        self.look()
        self.assertEqual((self.engine.answer.call_count, self.engine.store.read(DROPPED)[URL]["told"]), (0, False))
        self.mend(self.path)
        self.look()
        self.look()
        self.assertEqual((self.engine.answer.call_count, self.engine.store.read(DROPPED), self.merged), (1, {}, []))
        self.assertIn("you cancelled the merge", self.engine.answer.call_args.args[1])

    def test_a_refusal_stays_untold_until_the_file_is_mended_and_its_notice_stays_after(self):
        self.engine.store.write(MERGING, {})
        tell_run(self.engine, self.cfg(), URL, "repo/DE-5", "its checks failed")
        self.look()
        self.assertEqual(self.engine.answer.call_count, 0)
        self.mend(self.path)
        self.look()
        self.assertEqual((self.engine.answer.call_count, self.engine.store.read(DROPPED)[URL]["told"], self.merged), (1, True, []))

    def test_a_file_that_is_taken_away_ends_the_go(self):
        self.path.unlink()
        self.look()
        self.assertEqual((self.engine.store.read(MERGING), self.merged), ({}, []))


class Checkouts(Broken, Case):
    def setUp(self):
        super().setUp()
        self.run_ = self.to_verify()
        self.run_.stands, self.run_.pr = "finished", URL
        self.engine.save(self.run_)
        self.engine.store.save(Run("repo", "reply-9", str(self.root), "main", to_draft(), branch=self.run_.branch, pr=URL, replying=True, worktree=self.run_.worktree))

    def begin(self, key, **fields):
        return self.engine.start("repo", key, self.root, "main", to_draft(), self.source, pr=URL, **fields)

    def test_no_fix_reply_or_review_starts_on_the_pr(self):
        path = self.cut("reply-9")
        for key, fields in (("ci-9", {"fixing": True}), ("conflict-9", {"fixing": True, "resolving": True}), ("rev-9", {"independent": True})):
            with self.subTest(key), self.assertRaisesRegex(Stop, str(path)):
                self.begin(key, **fields)
            self.assertFalse(self.engine.store.exists("repo", key))

    def test_the_guards_count_it_and_one_on_another_pr_is_left_alone(self):
        self.engine.store.save(Run("repo", "reply-8", str(self.root), "main", to_draft(), pr=LOWER))
        self.cut("reply-8")
        self.engine.store.path("repo", "reply-9").unlink()
        self.assertEqual((self.engine.other_run(self.run_), self.engine.writer_on(self.run_)), (False, False))
        self.engine.store.save(Run("repo", "reply-9", str(self.root), "main", to_draft(), pr=URL))
        self.cut("reply-9")
        self.assertEqual((self.engine.other_run(self.run_), self.engine.writer_on(self.run_)), (True, True))

    def test_a_fix_takes_no_checkout_it_can_share(self):
        fix = Run("repo", "ci-9", str(self.root), "main", to_draft(), pr=URL, fixing=True)
        path = self.cut("reply-9")
        with self.assertRaisesRegex(Stop, str(path)):
            self.engine._pr_checkout(fix)

    def test_no_second_ai_review_is_due(self):
        self.run_.wants_review = True
        self.engine.save(self.run_)
        self.tools.pr = {"isDraft": True, "state": "OPEN", "headRefOid": "a1", "baseRefName": "main"}
        for cut, begun in ((True, 0), (False, 1)):
            with self.subTest(cut=cut), mock.patch.object(type(self.engine), "reviewable", lambda engine, run: run.key == "DE-1"), mock.patch("workshop.tick.begin_independent") as begin, contextlib.redirect_stdout(io.StringIO()):
                path = self.engine.store.path("repo", "reply-9")
                self.cut("reply-9") if cut else path.unlink()
                start_reviews(self.engine, {"repos": {"repo": {"path": str(self.root)}}, "max_active": 9})
                self.assertEqual(begin.call_count, begun)

    def test_the_deny_on_protected_files_stays(self):
        rules = protected_edits(self.tools.work)
        for cut in (True, False):
            with self.subTest(cut=cut):
                path = self.engine.store.path("repo", "reply-9")
                self.cut("reply-9") if cut else path.unlink()
                text = json.dumps({"permissions": {"deny": rules}})
                self.engine.store.write(SETTINGS, {self.run_.worktree: {"before": None, "wrote": text}})
                self.engine._lock_protected(self.run_, False)
                found = json.loads(self.engine.store.read(SETTINGS)[self.run_.worktree]["wrote"])
                self.assertEqual(found["permissions"]["deny"], protected_edits(self.tools.work) if cut else [])


class LiveCheck(Broken, test_live_check.Release):
    """A run inside a live check whose file can't be read."""

    def go(self, **fields):
        run = self.land(test_live_check.LINE)
        store = self.inside(run)
        store.save(self.one("2", **fields))
        self.path = store.path("scratch", "2")
        self.whole = self.path.read_bytes()
        self.path.write_text("{", encoding="utf-8")

    def verdict(self):
        advance_all(self.engine)
        run = self.engine.store.load("r", "7")
        report = self.engine.store.files(run) / "live-check.md"
        return report.read_text(encoding="utf-8").split()[-1] if report.exists() else ""

    def test_there_is_no_verdict_until_the_file_is_mended(self):
        for fields, verdict in (({"stands": "stop", "reason": "CI is red."}, "FAILED"), ({"stands": "finished", "pr": "https://example.test/s/pull/2"}, "PASS")):
            with self.subTest(verdict):
                self.doCleanups()
                self.setUp()
                self.go(**fields)
                self.assertEqual([self.verdict(), self.verdict()], ["", ""])
                self.assertEqual(len([e for e in self.events("check_failed") if str(self.path) in e["reason"]]), 1)
                self.path.write_bytes(self.whole)
                self.assertEqual(self.verdict(), verdict)

    def test_a_run_left_out_at_the_budget_is_dropped_before_the_check_ends(self):
        self.go(stands="working")
        with mock.patch.object(type(self.engine), "live_spent", lambda engine, run: 99.0):
            self.assertEqual(self.verdict(), "")
            self.path.write_bytes(self.whole)
            self.assertEqual(self.verdict(), "OVER_BUDGET")
        self.assertIn(("drop", "2"), [argv for _, argv in self.tools.inner_calls])

    def under_way(self):
        """The check with its agent at work, and then the file of a run inside cut off."""
        run = self.land(test_live_check.LINE)
        store = self.inside(run)
        store.save(self.one("2", stands="working"))
        advance_all(self.engine)
        self.path = store.path("scratch", "2")
        self.whole = self.path.read_bytes()
        self.path.write_text("{", encoding="utf-8")
        return self.engine.store.load("r", "7")

    def test_the_turn_that_ended_gives_the_verdict_once_the_file_is_mended(self):
        run = self.under_way()
        report = self.engine.store.files(run) / "live-check.md"
        report.write_text("Ran it.\n\nVERDICT: PASS\n", encoding="utf-8")
        self.tools.statuses[run.step_agent] = "idle"
        for _ in range(3):
            advance_all(self.engine)
        self.assertEqual((self.engine.store.load("r", "7").stands, self.events("step")[-1]["state"]), ("working", "running"))
        self.path.write_bytes(self.whole)
        self.assertEqual(self.verdict(), "FAILED")  # the run inside had not delivered when the agent ended its turn
        self.assertIn("Ran it.", report.read_text(encoding="utf-8"))
        self.assertEqual(len(self.tools.prompts), 1)

    def test_the_agent_of_a_check_over_budget_ends_and_none_starts_again(self):
        pane = self.under_way().step_pane
        with mock.patch.object(type(self.engine), "live_spent", lambda engine, run: 99.0):
            for _ in range(3):
                self.assertEqual(self.verdict(), "")
            self.assertEqual((self.tools.closed.count(pane), len(self.tools.prompts)), (1, 1))
            self.path.write_bytes(self.whole)
            self.assertEqual(self.verdict(), "OVER_BUDGET")
        self.assertEqual(len(self.tools.prompts), 1)

    def test_a_check_starts_no_agent_until_the_file_is_mended(self):
        self.go(stands="working")
        for prompts in (0, 1):
            advance_all(self.engine)
            advance_all(self.engine)
            self.assertEqual(len(self.tools.prompts), prompts)
            self.path.write_bytes(self.whole)


class UsageLimits(Broken, test_workstream_lead.Lead):
    def test_the_lead_and_the_rating_job_count_it_too(self):
        self.engine.store.save(Run("repo", "DE-2", "/repo", "main", to_draft(), stands="stop"))
        self.cut("DE-2")
        self.on()
        self.open()
        with mock.patch.object(rate, "_flagged", return_value=["repo/DE-3"]), mock.patch.object(rate, "_waiting", return_value=False), mock.patch.object(rate, "on_its_own"):
            rate.tick_last(self.engine, {"repos": {}}, self.root)
        self.assertEqual(self.counted, [1, 1])


for _case in (LiveCheck, UsageLimits):
    for _name in dir(_case):
        if _name.startswith("test_") and _name not in vars(_case):
            setattr(_case, _name, None)  # those of the class it builds on run in its own file
del _case  # or its tests run twice


if __name__ == "__main__":
    unittest.main()
