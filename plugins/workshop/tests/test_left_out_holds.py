"""While a run file can't be read, no act across runs goes on, and none is lost: docs/reference/run-files.md, "A run file that can't be read"."""

import isolation  # noqa: F401
import contextlib
import io
import json
import random
import unittest
from dataclasses import replace
from unittest import mock

import test_finding_1268_mark_outlives_the_log
import test_live_check
import test_protected_edit_rights
import test_run_format
import test_second_ai_review
import test_second_check
import test_workstream_lead
from cli_patch import cli_patch
from fakes import Case, to_draft
from test_merge_by_tick import RED, URL
from test_engine_dropping import git
from test_shared_holds import LOWER, Holds
from workshop import tick
from workshop.engine import SWEEPS
from workshop.engine_base import APPROVALS, DROPPED, MERGE_HEADS, MERGES, MERGING, SETTINGS, UPDATES
from workshop.features import merge_soon, leftovers, protected_edit, rate, slots
from workshop.features.status import show_status
from workshop.merging import cancel, finish_saved, refused_to, tell_run
from workshop.shell import ToolError
from workshop.store import FORMAT, Run, Unreadable, Waits
from workshop.tools import protected_edits

GO = {"approved": "a1", "from": "a1", "base": "b1", "branch": "main", "checks": ["ci"], "since": 0.0, "rounds": 0, "run": "", "ready": True}
BOOKS = {"events.jsonl", "slots.json", "github.json", "github.lock", "reconcile.json", "follow-ups.json", "merge-clashes.json", "digest.json", "machine.json", "machine.lock"}  # what a tick writes with no act


class Broken:
    def cut(self, key="DE-0", repo="else", store=None):
        """Cuts off a run file, by default of another repo, where nothing says which PR the run is on."""
        store = store or self.engine.store
        self.path = store.path(repo, key)
        if not self.path.exists():
            store.save(Run(repo, key, "/x", "main", {"name": "x", "steps": []}))
        self.whole = self.path.read_bytes()
        self.path.write_text("{", encoding="utf-8")
        return self.path

    def mend(self):
        self.path.write_bytes(self.whole)

    def breaks(self, name, *cut):
        """The file breaks during the tick, as this tool is called."""
        real = getattr(self.tools, name)
        return mock.patch.object(self.tools, name, lambda *given, **more: (self.cut(*cut), real(*given, **more))[1])


def only_its_own(case):
    """Turns off the tests of the class it builds on, which run in their own file."""
    for name in dir(case):
        if name.startswith("test_") and name not in vars(case):
            setattr(case, name, None)
    return case


@only_its_own
class Reply(Broken, test_second_ai_review.Review):
    def test_the_reply_to_a_second_ai_review_is_not_lost(self):
        self.review(test_second_ai_review.BLOCKED)
        begin = lambda engine, cfg, url, found="": engine.start("repo", "reply-9", self.root, "main", to_draft(), self.source, pr=url, replying=True)
        with mock.patch.object(tick, "begin_reply", begin), contextlib.redirect_stdout(io.StringIO()):
            with self.breaks("pr_state"):
                tick.start_reviews(self.engine, self.cfg)
            self.assertEqual((self.path.read_text(encoding="utf-8"), self.reviews()[0].handed), ("{", False))
            self.mend()
            tick.start_reviews(self.engine, self.cfg)
        self.assertEqual((self.reviews()[0].handed, self.engine.store.exists("repo", "reply-9")), (True, True))


class Acts(Broken, Holds):
    """Each act across runs is due, and a run of another repo has a file that can't be read."""

    def setUp(self):
        super().setUp()
        self.now += 1e7  # so the hourly look and the weekly sweep are due
        self.begun, self.queue, self.act, self.repo = [], [], ("merge",), {}
        source = mock.Mock(**{"ready.side_effect": lambda: list(self.queue), "guard.return_value": "", "held.return_value": [], "body.return_value": "Fine.", "labels.return_value": [], "guarded": {}})
        self.engine.in_order = lambda repo, keys: keys
        does = {"begin": self.queue.clear, "begin_sweep": lambda: self.engine.store.write(SWEEPS, {"repo/docs": {"last": self.now}}), "begin_fix_ci": lambda: None, "begin_independent": lambda: self.change(reviewed_by="rev-9")}
        starts = [cli_patch(name, side_effect=lambda *_, name=name, **__: self.begun.append(name) or does[name]()) for name in does]
        for patch in (*starts, cli_patch("save_skipped"), cli_patch("make_source", return_value=source), mock.patch.object(tick, "work_item_pipeline"), mock.patch.object(tick, "left_queue", return_value=""), mock.patch.object(tick, "needs_labels", return_value=False)):
            patch.start()
            self.addCleanup(patch.stop)

    def rows(self):
        """What puts each act in line, and how often it went."""
        store, tools = self.engine.store, vars(self.tools)
        merged, begun = lambda: len(self.merged), lambda name: lambda: self.begun.count(name)
        return {
            "an approval a push cost": (lambda: store.write(APPROVALS, {URL: {"repo": "repo", "key": "DE-1", "had": ["sam"], "lost": [], "at": 0.0}}) and tools.update(approvers=lambda url: []), lambda: len(self.kinds("approvals_lost"))),
            "a saved merge": (lambda: self.ready() or store.write(MERGING, {URL: GO}), merged),
            "a pick of the tick": (lambda: setattr(self, "act", ("merge-finished", "merge")) or store.write(merge_soon.LOOK, {"pr": URL, "at": self.now}), merged),
            "an update to forget": (lambda: store.write(UPDATES, {LOWER: ["a1"]}) and tools.update(pr_state=lambda url, fresh=False: self.tools.pr | {"state": "MERGED" if url == LOWER else "OPEN"}), lambda: int(not store.read(UPDATES))),
            "a restack": (lambda: self.other("DE-0", pr=LOWER, branch="workshop/de-0", worktree="") and self.change(below="DE-0", base="workshop/de-0", below_head="abc123", phase="", unvetted="") or tools.update(tips={"workshop/de-0": "new"}, ancestor=False), lambda: min(1, len(tools.get("forced", [])))),
            "a fix of the watch": (lambda: self.repo.update(watch=True) or tools.update(ci=RED, behind=0), begun("begin_fix_ci")),
            "a second AI review": (lambda: self.change(wants_review=True), begun("begin_independent")),
            "a work item": (lambda: self.queue.append("DE-4"), begun("begin")),
            "a sweep": (lambda: self.repo.update(sweeps={"docs": "weekly"}), begun("begin_sweep")),
            "a merged PR": (lambda: self.tools.pr.update(state="MERGED", headRefOid="a1"), lambda: len(self.kinds("merged"))),
            "a review no run names": (lambda: self.other("rev-9", independent=True, stands="stop", worktree=""), lambda: len(self.kinds("dropped"))),
            "a look at leftovers": (lambda: None, lambda: int("looked" in store.read(leftovers.STATE))),
        }

    def look(self):
        self.now += 600
        cfg = self.cfg(self.act) | {"max_active": 9}
        cfg["repos"]["repo"] |= self.repo
        with contextlib.redirect_stdout(io.StringIO()):
            leftovers.consult(self.engine, cfg)
            merge_soon.between_runs(self.engine, cfg)
            tick.tick(self.engine, cfg)

    def state(self):
        return {path.name: text for path, text in self.saved() if path.name not in BOOKS}

    def held(self, *names, **cut):
        """Two ticks past the bad file leave each act undone and its state as it was."""
        self.doCleanups()
        self.setUp()
        rows = self.rows()
        for name in names:
            rows[name][0]()
        self.other("check-DE-1", check_of="DE-1", stands="stop", pr="", worktree="")
        self.cut(**cut)
        before = self.state()
        self.look()
        self.look()
        self.assertEqual((sum(rows[name][1]() for name in names), self.begun, self.merged), (0, [], []))
        self.assertEqual(self.state(), before)
        return rows[names[0]][1]

    def test_each_act_waits_and_goes_once_after_the_mend(self):
        for name in self.rows():
            with self.subTest(name):
                went = self.held(name)
                self.mend()
                self.look()
                self.look()
                self.assertEqual(went(), 1)

    def test_property_no_act_goes_on_whatever_file_is_bad(self):
        dice, names = random.Random(1627), list(self.rows())
        for _ in range(12):
            acts, (key, repo) = dice.sample(names, 3), dice.choice((("DE-0", "else"), ("DE-1", "repo"), ("prep-DE-8", "repo"), ("reply-8", "repo")))
            with self.subTest(acts=acts, key=key):
                self.held(*acts, key=key, repo=repo)

    def test_an_act_the_file_stops_midway_is_not_lost(self):
        for name in ("a saved merge", "a fix of the watch"):
            with self.subTest(name):
                self.doCleanups()
                self.setUp()
                put, went = self.rows()[name]
                put()
                with self.breaks("checks"):
                    self.look()
                self.assertEqual((self.path.read_text(encoding="utf-8"), went()), ("{", 0))
                self.mend()
                self.look()
                self.look()
                self.assertEqual(went(), 1)

    def test_an_answer_that_waits_for_a_slot_still_goes(self):
        self.other("DE-6", stands="working", queued_at=1.0)
        self.cut()
        with mock.patch.object(type(self.engine), "resume_answer") as resumed:
            self.look()
        self.assertEqual([call.args[0].key for call in resumed.call_args_list], ["DE-6"])


class Merges(Broken, Holds):
    def test_nobody_merges_any_pr_and_each_saved_merge_stays(self):
        for saved in ({}, {URL: GO}, {URL: GO | {"no_go": True}}):
            with self.subTest(saved):
                self.doCleanups()
                self.setUp()
                self.ready()
                self.engine.store.write(MERGING, saved)
                path = str(self.cut())
                for go, person in ((self.person, True), (self.principal, False)):
                    with self.assertRaisesRegex(Waits, f"{URL} isn't merged: {path}.*workshop doctor`\\.$"):
                        go()
                    self.assertIn(path, refused_to(self.engine, self.cfg(), URL, person=person))
                self.assertEqual((self.ticked(), finish_saved(self.engine, self.cfg(), URL)), ([], not saved))
                self.assertEqual(self.engine.store.read(MERGING), saved)


class Lists(Broken, Holds):
    """A PR that a run listed, while the file of that run can't be read."""

    def setUp(self):
        super().setUp()
        self.ready()
        folder = self.engine.store.files(self.other("DE-5", stands="wait", pr=""))
        (folder / MERGES).write_text(f"{URL}\n", encoding="utf-8")
        (folder / MERGE_HEADS).write_text(json.dumps({URL: "a1"}), encoding="utf-8")
        self.engine.store.write(MERGING, {URL: GO | {"since": self.now, "run": "repo/DE-5"}})
        self.engine.answer = mock.Mock()
        self.cut("DE-5", "repo")

    def look(self):
        with contextlib.redirect_stdout(io.StringIO()):
            self.waited()
            self.waited()
        return self.engine.answer.call_count

    def test_the_saved_go_waits_and_ends_as_usual_once_the_file_is_mended(self):
        self.tools.ci = RED
        self.assertEqual((self.look(), list(self.engine.store.read(MERGING))), (0, [URL]))
        self.mend()
        self.assertEqual((self.look(), self.engine.store.read(MERGING), self.merged), (1, {}, []))
        self.assertIn("Not merged", self.engine.answer.call_args.args[1])

    def test_a_file_that_is_taken_away_ends_the_go(self):
        self.path.unlink()
        self.assertEqual((self.look(), self.engine.store.read(MERGING), self.merged), (0, {}, []))

    def test_the_run_hears_of_a_cancel_or_a_refusal_once_after_the_mend(self):
        refuse = lambda: self.engine.store.write(MERGING, {}) and tell_run(self.engine, self.cfg(), URL, "repo/DE-5", "its checks failed")
        for act, said, notices in ((lambda: cancel(self.engine, self.cfg(), URL), "you cancelled the merge", []), (refuse, "its checks failed", [True])):
            with self.subTest(said):
                self.doCleanups()
                self.setUp()
                act()
                self.assertEqual((self.look(), self.engine.store.read(DROPPED)[URL]["told"]), (0, False))
                self.mend()
                self.assertEqual((self.look(), [one["told"] for one in self.engine.store.read(DROPPED).values()], self.merged), (1, notices, []))
                self.assertIn(said, self.engine.answer.call_args.args[1])


class Checkouts(Broken, Case):
    def setUp(self):
        super().setUp()
        self.run_ = self.to_verify()
        self.run_.stands = "stop"
        self.engine.save(self.run_)
        self.tools.work.mkdir(exist_ok=True)
        self.cut()

    def test_no_run_starts_and_nothing_is_claimed(self):
        for key, fields in (("DE-1", {"restart": True}), ("DE-4", {}), ("ci-9", {"pr": URL, "fixing": True}), ("rev-9", {"pr": URL, "independent": True}), ("check-DE-1", {"check_of": "DE-1"})):
            with self.subTest(key):
                saved = lambda: (self.engine.store.all(), self.engine.store.history(), self.tools.worktrees)
                before = saved()
                with self.assertRaisesRegex(Waits, str(self.path)):
                    self.engine.start("repo", key, self.root, "main", to_draft(), self.source, **fields)
                self.assertEqual(saved(), before)

    def test_a_dropped_run_keeps_its_worktree_with_the_reason_until_the_mend(self):
        pane = self.run_.pane
        run = self.engine.drop(self.run_)
        self.assertIn(str(self.path), self.engine.kept_why(run))  # what `workshop status` prints
        with self.assertRaisesRegex(ToolError, str(self.path)):
            self.engine.tidy(run)
        self.assertEqual((run.how, self.tools.removed, pane in self.tools.closed), ("dropped", [], False))
        self.mend()
        self.tools.ahead_count = 0
        self.assertIn("worktree removed", self.engine.tidy(run))

    def test_a_stopped_run_with_a_closed_work_item_stays_and_says_why_once(self):
        for _ in range(2):
            self.engine.tidy_closed(self.engine.store.load("repo", "DE-1"))
        self.assertEqual((self.engine.store.load("repo", "DE-1").stands, self.tools.removed), ("stop", []))
        self.assertEqual([str(self.path) in e["reason"] for e in self.engine.store.history() if e["type"] == "kept_worktree"], [True])

    def test_a_pane_runs_can_share_stays_where_the_worktree_has_gone(self):
        pane, self.tools.has_branch = self.run_.pane, lambda *_: True
        self.engine._regrow(self.run_)
        self.assertNotIn(pane, self.tools.closed)

    def test_the_deny_on_protected_files_stays(self):
        self.run_.stands, rules = "finished", protected_edits(self.tools.work)
        self.engine.save(self.run_)
        for denied in (rules, []):
            self.engine.store.write(SETTINGS, {self.run_.worktree: {"before": None, "wrote": json.dumps({"permissions": {"deny": rules}})}})
            self.engine._lock_protected(self.run_, False)
            self.assertEqual(json.loads(self.engine.store.read(SETTINGS)[self.run_.worktree]["wrote"])["permissions"]["deny"], denied)
            self.mend()

    def test_a_list_of_every_run_is_refused_where_the_file_is_mended_between_its_reads(self):
        store, read = self.engine.store, self.engine.store.all
        with mock.patch.object(store, "all", lambda: (read(), self.mend())[0]):
            self.assertRaises(Unreadable, store.every)


@only_its_own
class Commands(test_run_format.Case):
    ACTS = (("start", "r", "T"), ("start", "r", "T", "--restart"), ("pr", URL), ("reply", URL), ("fix-ci", URL), ("fix-conflict", URL), ("prepare", "T"), ("sweep", "r", "docs"), ("merge", URL), ("merge-listed", "r/1"))

    def saved(self):
        files = {str(path): path.read_bytes() for path in self.store.root.rglob("*") if path.suffix in (".json", ".md")}
        return files, [event for event in self.store.history() if not event["type"].startswith("lock")]

    def test_each_command_that_acts_across_runs_is_refused_before_it_does_anything(self):
        self.rewrite("1")
        path = self.rewrite("2").rename(self.store.path("else", "2"))
        path.write_text("{", encoding="utf-8")
        self.assertIn(f"left out  {path} can't be read, see workshop doctor", self.main("status")[1])
        for argv in self.ACTS:
            with self.subTest(argv):
                before = self.saved()
                code, _, err = self.main(*argv)
                self.assertEqual((code, len(err.strip().splitlines()), self.saved()), (1, 1, before), err)
                self.assertRegex(err, f"{path} can't be read.*workshop doctor")
        path = self.rewrite("1", format=FORMAT + 1)
        for argv in self.ACTS:  # an unknown format is refused in its own words
            code, _, err = self.main(*argv)
            self.assertEqual((code, self.error(path) in err), (1, True), (argv, err))


@only_its_own
class LiveCheck(Broken, test_live_check.Release):
    """A run inside a live check whose file can't be read."""

    def go(self, begun=False, **fields):
        run = self.land(test_live_check.LINE)
        store = self.inside(run)
        store.save(self.one("2", **fields))
        if begun:  # its agent is at work before the file is cut off
            tick.advance_all(self.engine)
        self.cut("2", "scratch", store)
        return self.engine.store.load("r", "7")

    def verdict(self):
        tick.advance_all(self.engine)
        report = self.engine.store.files(self.engine.store.load("r", "7")) / "live-check.md"
        return report.read_text(encoding="utf-8").split()[-1] if report.exists() else ""

    def test_there_is_no_verdict_until_the_file_is_mended(self):
        for fields, verdict in (({"stands": "stop", "reason": "CI is red."}, "FAILED"), ({"stands": "finished", "pr": "https://example.test/s/pull/2"}, "PASS")):
            with self.subTest(verdict):
                self.doCleanups()
                self.setUp()
                self.go(**fields)
                self.assertEqual([self.verdict(), self.verdict(), *self.tools.prompts], ["", ""])  # and no agent starts
                self.assertEqual(len([e for e in self.events("check_failed") if str(self.path) in e["reason"]]), 1)
                self.mend()
                self.assertEqual(self.verdict(), verdict)

    def test_the_turn_that_ended_gives_the_verdict_once_the_file_is_mended(self):
        run = self.go(begun=True, stands="working")
        report = self.engine.store.files(run) / "live-check.md"
        report.write_text("Ran it.\n\nVERDICT: PASS\n", encoding="utf-8")
        self.tools.statuses[run.step_agent] = "idle"
        for _ in range(3):
            tick.advance_all(self.engine)
        self.assertEqual((self.engine.store.load("r", "7").stands, self.events("step")[-1]["state"]), ("working", "running"))
        self.mend()
        self.assertEqual(self.verdict(), "FAILED")  # the run inside had not delivered when the agent ended its turn
        self.assertIn("Ran it.", report.read_text(encoding="utf-8"))

    def test_over_budget_its_agent_ends_and_the_run_inside_is_dropped_before_the_check_ends(self):
        run = self.go(begun=True, stands="working")
        self.inside(run).save(self.one("3", stands="working"))
        dropped = lambda: {argv[1] for _, argv in self.tools.inner_calls if argv[0] == "drop"}
        with mock.patch.object(type(self.engine), "live_spent", lambda engine, run: 99.0):
            self.assertEqual([self.verdict() for _ in range(3)], [""] * 3)
            self.assertEqual((self.tools.closed.count(run.step_pane), dropped()), (1, {"3"}))
            self.mend()
            self.assertEqual((self.verdict(), dropped()), ("OVER_BUDGET", {"2", "3"}))
        self.assertEqual(len(self.tools.prompts), 1)


@only_its_own
class UsageLimits(Broken, test_workstream_lead.Lead):
    def test_the_lead_and_the_rating_job_count_it_too(self):
        self.cut()
        self.on()
        self.open()
        with mock.patch.object(rate, "_flagged", return_value=["repo/DE-3"]), mock.patch.object(rate, "_waiting", return_value=False), mock.patch.object(rate, "on_its_own"), contextlib.redirect_stdout(io.StringIO()):
            rate.tick_last(self.engine, {"repos": {}}, self.root)
            slots.look(self.engine, {"repos": {}})
            show_status(self.engine, {"repos": {}})
        self.assertEqual(self.counted, [1, 1, 1, 1])


@only_its_own
class SecondCheck(Broken, test_second_check.Checks):
    def test_a_second_check_waits_with_no_mark_and_starts_after_the_mend(self):
        self.delivery()
        self.cut()
        self.tick()
        self.assertEqual((self.checks(), self.run_().check_tried), ([], ""))
        self.mend()
        self.tick()
        self.assertEqual(len(self.checks()), 1)

    def test_a_check_never_stops_over_the_file_of_its_delivery(self):
        unsent = {"worktree": "", "pane": "", "step_pane": "", "step_agent": "", "phase": ""}
        for fields, midway in ((unsent, False), ({}, False), ({}, True)):
            with self.subTest(fields=fields, midway=midway):
                self.doCleanups()
                self.setUp()
                self.delivery()
                self.tick()
                self.engine.store.save(replace(self.checks()[0], **fields))
                sent = len(self.tools.prompts)
                with self.breaks("turn_end", "DE-1", "repo") if midway else contextlib.nullcontext(self.cut("DE-1", "repo")):
                    for _ in range(2):
                        self.report(test_second_check.SAFE)
                self.assertEqual((self.path.read_text(encoding="utf-8"), self.checks()[0].stands, len(self.tools.prompts)), ("{", "working", sent))
                self.mend()
                self.engine.advance(self.checks()[0])
                self.assertEqual(self.report(test_second_check.SAFE).how, "reviewed")

    def test_a_retry_of_a_stopped_check_is_refused_and_nothing_is_saved(self):
        check = self.checked(test_second_check.NO_VERDICT)
        self.cut("DE-1", "repo")
        before = (self.checks(), self.engine.store.history())
        with self.assertRaisesRegex(Unreadable, str(self.path)):
            self.engine.retry(check)
        self.assertEqual((self.checks(), self.engine.store.history()), before)


@only_its_own
class ForcePush(Broken, test_finding_1268_mark_outlives_the_log.MarkOutlivesTheLog):
    """A push that replaces the branch, with real git. The run is at its draft PR."""

    def at_its_pr(self):
        run = self.run_on_top("working")
        run.step = run.index_of("open-pr")
        self.engine.store.save(run)
        return run

    def push(self):
        """Two ticks, and what they leave: where the run stands, and what the log says of the wait."""
        for _ in range(2):
            run = self.engine.advance(self.engine.store.load("r", "DE-1"))
        return run.stands, [e["reason"] for e in self.engine.store.events(run) if str(self.path) in e.get("reason", "")]

    def test_work_marked_by_a_run_that_is_left_out_stays_on_origin(self):
        theirs = self.take_theirs_long_ago()
        self.all_as_one(theirs)
        self.engine.store.save(replace(self.at_its_pr(), key="ci-1", fixing=True))
        self.push_and_forget(self.engine.store.load("r", "ci-1"), theirs)
        git(self.work, "rebase", "-q", "--onto", self.below_head, "HEAD~1")
        was = self.tip()
        self.cut("ci-1", "r")
        stands, said = self.push()
        self.assertEqual((stands, len(said), self.tip()), ("working", 1, was), said)
        self.mend()
        self.assertEqual((self.push()[0], self.tip()), ("stop", was))
        self.assertIn("drop work that isn't clearly this run's", self.engine.store.load("r", "DE-1").reason)

    def test_a_commit_of_the_run_waits_and_a_push_that_drops_nothing_goes(self):
        run = self.at_its_pr()
        git(self.work, "commit", "-q", "--amend", "-m", "ours again")
        now = self.commit(self.work, "more")
        self.cut()
        self.engine._push(run, self.work)
        self.assertEqual(self.tip(), now)
        git(self.work, "reset", "-q", "--hard", "HEAD~1")
        self.assertEqual((self.push()[0], self.tip()), ("working", now))
        self.mend()
        self.push()
        self.assertEqual(self.tip(), git(self.work, "rev-parse", "HEAD"))


@only_its_own
class ProtectedFiles(Broken, test_protected_edit_rights.PrText):
    def test_one_bad_file_holds_up_no_other_pr_and_loses_no_line(self):
        self.on_github()
        sent, line = [], {"lines": {".mcp.json": "- `.mcp.json`: it moved"}, "branch": [".mcp.json"]}
        self.tools.edit_pr_body = lambda work, pr, text: sent.append(pr)
        self.engine.store.write(protected_edit.LISTED, {key: {"repo": "repo", "key": key, "found": line} for key in ("ci-6", "DE-1")})
        self.cut("ci-6", "repo")
        for listed in (["DE-1"], ["DE-1", "ci-6"]):
            protected_edit.tick_ended(self.engine, {})
            self.assertEqual(sent, listed)
            self.mend()


if __name__ == "__main__":
    unittest.main()
