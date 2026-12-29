"""The next PR in line gets its branch ready early, and a waiting merge starts once its checks pass: features/merge_soon.md."""

import isolation  # noqa: F401
import contextlib
import io
import random
import tomllib
import unittest
from datetime import UTC, datetime
from functools import partial
from unittest import mock

import test_merge_by_tick
from test_merge_by_tick import GREEN, RED, RUNNING, TOP, URL
from workshop import tick
from workshop.engine_base import BASES, CI_SETTLE, DROPPED, TICK_MERGES, TICK_MERGE_HELD, MERGE_ROUNDS, MERGING
from workshop.features import merge_by_tick, merge_soon, merge_clash
from workshop.merging import TICK_MERGE_LOCK, finish_merges, sole
from workshop.shell import Offline, ToolError
from workshop.store import stamp
from workshop.tools import Tools

EXTRA = {"name": "eval", "state": "IN_PROGRESS", "link": ""}


class Soon(test_merge_by_tick.Lands):
    """The next in line is one commit behind main, whose checks still run."""

    def setUp(self):
        super().setUp()
        self.behind, self.tip, self.merged_at = 1, RUNNING, []
        against = self.tools.against_base
        self.tools.against_base = lambda url, head: against(url, head) | {"behind": self.behind}
        self.tools.merge = lambda url, admin, sha: (self.merged.append((url, sha)), self.merged_at.append(self.now))

    def saved(self):
        return self.engine.store.read(MERGING).get(URL)

    def a_draft_each(self):
        ready = set()
        self.tools.pr_state = lambda url, fresh=False: {"state": "OPEN", "isDraft": url not in ready, "baseRefName": "main", "reviewDecision": ""}
        self.tools.mark_ready = lambda work, url: ready.add(url)

    def update_lands(self, checks=GREEN):
        self.behind, self.tools.heads, self.tools.ci_head, self.tools.ci = 0, ["u1"], "u1", checks
        self.tools.parented = {"u1": ["a1", "base1"]}

    def finish(self, after=CI_SETTLE):
        self.now += after
        with contextlib.redirect_stdout(io.StringIO()):
            finish_merges(self.engine, self.cfg())
        return self.merged

    def logged(self, kind):
        return [e for e in self.engine.store.history() if e["type"] == kind]

    def test_the_branch_is_brought_up_to_date_while_the_base_runs_and_the_pr_stays_a_draft(self):
        self.assertEqual(self.tick(), [])
        self.assertEqual(self.tools.updated, [(URL, "a1")])
        self.assertTrue(self.tools.pr["isDraft"])
        self.assertEqual({key: self.saved()[key] for key in ("from", "tick", "draft", "no_go")}, {"from": "a1", "tick": True, "draft": True, "no_go": True})

    def test_a_pr_that_another_rule_stops_gets_no_early_update(self):
        for why, stop in (
            ("an open thread", lambda: setattr(self.tools, "open_threads", lambda url: 1)),
            ("changes asked for", lambda: self.tools.pr.update(reviewDecision="CHANGES_REQUESTED")),
            ("put back to draft", lambda: setattr(self.tools, "timeline_events", test_merge_by_tick.TO_DRAFT)),
            ("a failed check on the base", lambda: setattr(self, "tip", RED)),
            ("a missing approval", self.no_approval),
        ):
            with self.subTest(why):
                self.setUp()
                stop()
                self.tick()
                self.assertEqual((getattr(self.tools, "updated", []), self.saved(), self.tools.pr["isDraft"], self.tools.notes), ([], None, True, []))

    def no_approval(self):
        self.tools.pr.update(reviewDecision="REVIEW_REQUIRED")
        cfg = self.cfg()
        cfg["repos"]["repo"]["without_me"].pop("admin")  # an admin merge needs none
        self.cfg = lambda act=("merge-finished", "merge"): cfg

    def test_a_pr_that_needs_nothing_from_the_base_gets_no_update_and_is_first_in_line(self):
        self.behind = 0
        self.tick()
        self.assertEqual((getattr(self.tools, "updated", []), self.saved()), ([], None))
        self.assertEqual(list(self.engine.store.read(merge_by_tick.NEXT)), [URL])

    def test_none_goes_past_the_one_first_in_line(self):
        self.other("DE-2", pr=TOP)
        against = self.tools.against_base
        self.tools.against_base = lambda url, head: against(url, head) | {"behind": 0 if url == URL else 1}
        self.tick()
        self.assertEqual((list(self.engine.store.read(merge_by_tick.NEXT)), getattr(self.tools, "updated", [])), ([URL], []))

    def test_it_merges_once_its_own_checks_and_those_on_the_base_have_passed(self):
        for first in ("own", "base"):
            with self.subTest(first=first):
                self.setUp()
                self.tick()
                self.update_lands(GREEN if first == "own" else RUNNING)
                if first == "base":
                    self.tip = GREEN
                self.assertEqual(self.finish(), [])
                self.tip, self.tools.ci = GREEN, GREEN
                self.assertEqual(self.finish(1), [(URL, "u1")])
                self.assertEqual(self.finish(), [(URL, "u1")])  # a second look at it does nothing
                self.assertEqual(len(self.logged("merged_by_tick")), 1)

    def test_a_failed_check_on_the_base_stops_the_merge_and_tells_nobody_until_it_passes(self):
        self.tick()
        self.update_lands()
        self.tip = RED
        self.assertEqual(self.finish(), [])
        self.assertEqual((self.tools.notes, self.tools.pr["isDraft"], self.saved()["rounds"]), ([], True, 1))
        self.assertEqual(self.engine.holds, {URL: "main is red: ci failed"})
        self.tip = GREEN
        self.assertEqual(self.finish(60), [(URL, "u1")])

    def test_status_tells_a_failed_check_on_the_base_from_checks_that_have_not_ended(self):
        cancelled = [{"name": "ci", "state": "CANCELLED", "link": ""}]  # a newer push does this, so it is no failure
        lint = [{"name": "lint", "state": "TIMED_OUT", "link": ""}]
        for tip, why in ((RED, "main is red: ci failed"), ([*RUNNING, *lint], "main is red: lint failed"), (RUNNING, "the checks on main haven't all passed"), (cancelled, "the checks on main haven't all passed")):
            with self.subTest(tip=tip):
                self.setUp()
                self.tick()
                self.update_lands()
                self.tip = tip
                self.finish()
                self.tick()
                self.assertEqual(self.status(), [f"unmerged repo/DE-1 {why}"])

    def test_a_red_merge_of_workshops_stops_the_next_one_and_status_says_why(self):
        self.tick()
        self.update_lands()
        earlier = {"slug": "o/r", "branch": "main", "commit": "m1", "red": ["ci"], "red_at": self.now, "at": self.now, "done": True, "repo": "repo", "files": []}
        self.engine.store.write(BASES, {"https://github.com/o/r/pull/1": earlier})
        self.tip, self.tools.behind = RED, lambda url, base, head: int(head != "tip")  # main has that merge, and the PR hasn't
        self.assertEqual(self.finish(), [])
        self.assertIn("CI on main is red after", self.engine.holds[URL])
        self.assertEqual((self.tools.notes, self.tools.pr["isDraft"], self.saved()["rounds"]), ([], True, 1))
        self.tip = GREEN
        self.assertEqual(self.finish(60), [(URL, "u1")])

    def took_in(self, took, tip=RED, own=RED):
        """The PR is at u1 with m1 of the base in it, whose own checks read `took`. The tip of the base is m2."""
        self.tick()
        self.update_lands(own)
        self.behind, self.tools.parented = 1, {"u1": ["a1", "m1"], "u2": ["u1", "m2"]}
        self.base = {"m1": took, "m2": tip}
        self.tools.commit_sha, self.tools.commit_checks = lambda repo, ref: "m2", lambda repo, sha: self.base[sha]

    def test_a_break_that_the_base_brought_in_waits_for_the_mend_and_then_merges(self):
        cancelled = [{"name": "ci", "state": "CANCELLED", "link": ""}]  # by the push after it, so nothing says m1 is sound
        for took, by_workshop, rounds in ((RED, False, 1), (RED, True, 1), (cancelled, False, 2)):
            with self.subTest(took=took[0]["state"], by_workshop=by_workshop):
                self.setUp()
                self.took_in(took)
                if by_workshop:
                    made = {"slug": "o/r", "branch": "main", "commit": "m1", "red": ["ci"], "red_at": self.now, "at": self.now, "done": True, "repo": "repo", "files": []}
                    self.engine.store.write(BASES, {"https://github.com/o/r/pull/1": made})
                    self.tools.behind = lambda url, base, head: 0  # each has m1 in it
                self.finish()
                self.finish(4000)  # past the hour that ends a wait for checks
                self.assertIn("main is red", self.engine.holds[URL].replace("CI on main", "main"))
                self.assertEqual((self.tools.updated, self.tools.notes, self.tools.pr["isDraft"], self.saved()["from"]), ([(URL, "a1")], [], True, "a1"))
                self.base["m2"] = GREEN
                self.finish()
                self.assertEqual((self.tools.updated[1:], self.tools.notes), ([(URL, "u1")], []))
                self.assertEqual({key: self.saved()[key] for key in ("approved", "from", "tick", "draft", "rounds")}, {"approved": "a1", "from": "u1", "tick": True, "draft": True, "rounds": rounds})
                self.behind, self.tools.heads, self.tools.ci_head, self.tools.ci = 0, ["u2"], "u2", GREEN
                self.assertEqual(self.finish(), [(URL, "u2")])

    LINK = "https://github.com/o/r/actions/runs/7/job/1"

    def mended_by_a_rerun(self, by_workshop=False, own=()):
        """The base stays at m1, which failed beside the PR and passes once its check is run again."""
        self.took_in(RED, own=[{"name": "ci", "state": "FAILURE", "link": self.LINK}, *own])
        self.behind, self.tools.commit_sha = 0, lambda repo, ref: "m1"
        if by_workshop:
            made = {"slug": "o/r", "branch": "main", "commit": "m1", "red": ["ci"], "red_at": self.now, "at": self.now, "done": True, "repo": "repo", "files": []}
            self.engine.store.write(BASES, {"https://github.com/o/r/pull/1": made})
            self.tools.behind = lambda url, base, head: 0  # each has m1 in it
        for checks in (RED, RUNNING):
            self.base["m1"] = checks
            self.finish()
            self.assertEqual((self.saved() is not None, self.tools.reruns, self.tools.notes), (True, [], []))
        self.base["m1"] = GREEN

    def test_a_base_mended_by_a_rerun_has_the_checks_of_the_pr_run_again_and_then_merges_it(self):
        for by_workshop in (False, True):
            with self.subTest(by_workshop=by_workshop):
                self.setUp()
                self.mended_by_a_rerun(by_workshop)
                self.finish()
                self.assertEqual((self.tools.reruns, self.tools.notes), ([[self.LINK]], []))
                self.finish(1)  # GitHub can still give the old result
                self.assertEqual((self.saved() is not None, len(self.tools.reruns)), (True, 1))
                self.tools.ci = RUNNING
                self.assertEqual(self.finish(), [])
                self.tools.ci = GREEN
                self.assertEqual((self.finish(), self.tools.updated, self.tools.notes), ([(URL, "u1")], [(URL, "a1")], []))

    def test_a_pr_that_fails_again_on_a_mended_base_ends_the_merge_and_tells_you(self):
        self.mended_by_a_rerun()
        self.finish()
        self.finish()
        self.assertEqual((self.saved(), len(self.tools.reruns), len(self.tools.notes)), (None, 1, 1))
        self.assertIn("Checks failed once it was up to date with main: ci.", self.logged("merge_held")[-1]["why"])

    def test_a_base_mended_by_a_rerun_that_has_moved_on_since_is_brought_in_and_uses_up_no_update(self):
        self.mended_by_a_rerun()
        self.behind, self.tools.commit_sha = 1, lambda repo, ref: "m2"
        self.base["m2"] = GREEN
        self.finish()
        self.assertEqual((self.tools.updated[1:], self.tools.reruns, self.saved()["rounds"]), ([(URL, "u1")], [], 1))

    def test_the_rerun_waits_for_the_other_checks_and_out_a_fault_and_you_hear_of_a_refusal(self):
        self.mended_by_a_rerun(own=[EXTRA])
        self.finish()
        self.assertEqual((self.saved() is not None, self.tools.reruns), (True, []))  # GitHub reruns no workflow that hasn't finished
        self.tools.ci = self.tools.ci[:1]
        with mock.patch.object(self.tools, "rerun_checks", side_effect=ToolError("HTTP 502")):
            self.finish()
        self.assertEqual((self.saved() is not None, self.tools.notes), (True, []))
        with mock.patch.object(self.tools, "run_head", return_value="a1"):  # a status can link to a run of any commit
            self.finish()
        self.assertEqual((self.saved(), self.tools.reruns, len(self.tools.notes)), (None, [], 1))
        self.assertIn("main failed too and has passed since", self.logged("merge_held")[-1]["why"])

    def test_status_gives_the_red_base_for_a_pr_that_took_the_break_in(self):
        self.took_in(RED)
        self.finish()
        self.tick()
        self.assertEqual(self.status(), ["unmerged repo/DE-1 main is red: ci failed"])

    def test_a_failed_check_that_the_base_did_not_bring_ends_the_merge_and_tells_you(self):
        self.took_in(GREEN, tip=GREEN)
        self.finish()
        self.assertEqual((self.saved(), self.tools.updated, len(self.tools.notes)), (None, [(URL, "a1")], 1))

    def test_a_pr_that_keeps_failing_beside_an_unproven_base_ends_after_three_updates(self):
        self.took_in([], tip=GREEN)
        self.engine.store.write(MERGING, {URL: self.saved() | {"rounds": MERGE_ROUNDS}})
        self.finish()
        self.assertEqual((self.saved(), self.tools.updated), (None, [(URL, "a1")]))
        self.assertIn("Checks failed once it was up to date with main: ci.", self.logged("merge_held")[-1]["why"])

    def test_no_second_update_past_another_rule_or_before_github_shows_the_mend(self):
        for why, stop, kept in (
            ("an open thread", lambda: setattr(self.tools, "open_threads", lambda url: 1), False),
            ("an order", lambda: self.change(merge_after="x"), True),
            ("an old compare", lambda: setattr(self, "behind", 0), True),
        ):
            with self.subTest(why):
                self.setUp()
                self.took_in(RED, tip=GREEN)
                stop()
                self.finish()
                self.assertEqual((self.tools.updated, self.saved() is not None), ([(URL, "a1")], kept))

    def test_after_a_merge_at_once_the_same_tick_readies_the_next_while_the_base_runs(self):
        self.a_draft_each()
        self.other("DE-2", pr=TOP)
        against = self.tools.against_base
        self.tools.against_base = lambda url, head: against(url, head) | {"behind": 0 if url == URL else 1}
        self.tools.merge = lambda url, admin, sha: (self.merged.append((url, sha)), setattr(self, "tip", RUNNING))
        self.tip = GREEN
        self.assertEqual(self.tick(), [(URL, "a1")])
        self.assertEqual(self.tools.updated, [(TOP, "a1")])
        self.assertEqual(list(self.engine.store.read(MERGING)), [TOP])

    def test_a_push_during_the_update_ends_the_wait_and_the_next_gets_the_turn(self):
        self.tick()
        self.tools.heads, self.tools.ci_head, self.tools.ci = ["x9"], "x9", RUNNING  # no merge of the base alone
        self.finish()
        self.assertEqual((self.saved(), self.engine.store.read(TICK_MERGES).get(URL), self.merged), (None, None, []))
        self.other("DE-2", pr=TOP)
        self.assertEqual(list(self.engine.store.read(MERGING)), [])
        self.tools.checks = lambda url: ("x9", RUNNING) if url == URL else ("a1", GREEN)
        self.behind = 1
        self.tick()
        self.assertEqual(list(self.engine.store.read(MERGING)), [TOP])

    def test_one_that_someone_else_marked_ready_is_left_to_the_principal(self):
        self.tick()
        self.update_lands()
        self.tools.pr["isDraft"], self.tip = False, GREEN
        self.assertEqual(self.finish(), [])
        self.assertIsNone(self.saved())
        self.tick()
        self.assertIn("no mark from the tick", self.engine.store.read(TICK_MERGE_HELD)[URL])

    def test_checks_that_leaving_draft_starts_keep_the_review_of_the_commit_before_the_update(self):
        self.tools.mark_ready = lambda work, url: (self.tools.pr.update(isDraft=False), setattr(self.tools, "ci", [*GREEN, EXTRA]))
        self.tick()
        self.update_lands()
        self.tip = GREEN
        self.assertEqual(self.finish(), [])
        self.assertEqual({key: self.saved().get(key) for key in ("approved", "from", "ready", "draft")}, {"approved": "a1", "from": "u1", "ready": True, "draft": None})
        self.tools.ci = [*GREEN, EXTRA | {"state": "SUCCESS"}]
        self.assertEqual(self.finish(), [(URL, "u1")])

    def test_a_draft_is_not_held_for_a_required_check_that_only_leaving_draft_starts(self):
        self.tools.required, self.tip = ("ci", "eval"), [*RUNNING, EXTRA]
        self.tools.mark_ready = lambda work, url: (self.tools.pr.update(isDraft=False), setattr(self.tools, "ci", [*GREEN, EXTRA | {"state": "SUCCESS"}]))
        self.tick()
        self.update_lands()
        self.tip = [*GREEN, EXTRA | {"state": "SUCCESS"}]
        self.finish()  # marks it ready, which starts the check
        self.assertFalse(self.tools.pr["isDraft"])
        self.assertEqual(self.finish(), [(URL, "u1")])

    def test_the_log_gives_the_wait_from_green_to_merge(self):
        with mock.patch("workshop.store.now", lambda: datetime.fromtimestamp(self.now, UTC).strftime("%Y-%m-%dT%H:%M:%SZ")):
            self.tick()
            self.update_lands()
            self.tip = GREEN
            self.finish(300)
        at = {}
        for kind in ("merge_updated", "merge_ready", "merged_by_tick"):
            self.assertEqual([e["pr"] for e in self.logged(kind)], [URL], kind)
            at[kind] = datetime.fromisoformat(self.logged(kind)[0]["at"]).timestamp()
        self.assertEqual((at["merge_ready"] - at["merge_updated"], at["merged_by_tick"] - at["merge_ready"]), (300, 0))
        self.assertEqual((self.logged("merge_ready")[0]["head"], self.logged("merge_ready")[0]["draft"]), ("u1", True))

    def test_the_log_has_the_time_of_the_last_check_on_the_pr_or_the_base_however_late_the_merge(self):
        for own, base in ((500, 400), (300, 600)):
            with self.subTest(own=own, base=base):
                self.setUp()
                self.tick()
                self.update_lands()
                self.tip, start = GREEN, self.now
                self.tools.checks_done, self.tools.commit_done = lambda url: start + own, lambda repo, sha: start + base
                self.finish(1200)
                self.assertEqual(stamp(self.logged("merge_ready")[0]["passed"]), int(start + max(own, base)))

    def test_a_merge_goes_on_with_no_time_in_the_log_where_github_gives_none(self):
        for done in (mock.Mock(side_effect=Offline("offline")), lambda repo, sha: 0.0):
            with self.subTest(done=done):
                self.setUp()
                self.tick()
                self.update_lands()
                self.tip = GREEN
                self.tools.checks_done, self.tools.commit_done = lambda url: self.now, done
                self.assertEqual(self.finish(), [(URL, "u1")])
                self.assertEqual(self.logged("merge_ready")[0]["passed"], "")

    def test_the_time_of_a_commit_is_that_of_its_last_check_run_or_status(self):
        runs, statuses = [{"completed_at": "2026-01-01T00:00:00Z"}, {"completed_at": None}], [{"updated_at": "2026-01-01T00:01:00Z"}]
        for late, wanted in ((statuses, "2026-01-01T00:01:00Z"), ([], "2026-01-01T00:00:00Z")):
            with self.subTest(wanted), mock.patch("workshop.etags.read", lambda path, shape: {"check_runs": runs, "statuses": late}):
                self.assertEqual(Tools().commit_done("o/r", "m1"), stamp(wanted))

    def test_a_process_busy_with_the_ticks_merges_is_left_to_them(self):
        self.tick()
        self.update_lands()
        self.tip = GREEN
        with sole(self.engine, TICK_MERGE_LOCK):
            self.assertEqual(self.finish(), [])
            self.assertEqual(self.tick(), [])
        self.assertIsNotNone(self.saved())


class Process(Soon):
    """`workshop merge-soon`, with the clock moved by its own waits."""

    def process(self, at=None, schedule="on, every 5min", commit=None, act=("merge-finished", "merge"), locked=lambda work: work()):
        at, waits = dict(at or {}), []
        self.shown, self.acts = schedule, act

        def wait(seconds):
            waits.append(seconds)
            self.now += seconds
            for when in [when for when in at if self.now >= when]:
                at.pop(when)()
            self.assertLess(len(waits), 400, "it never ended")

        self.engine.wait = wait
        with mock.patch.object(merge_soon, "config", lambda: self.cfg(act=self.acts)), mock.patch.object(merge_soon.schedule, "show", lambda: self.shown), mock.patch.object(merge_soon, "on_its_own") as self.restarted, mock.patch.object(merge_soon, "code_commit", return_value=commit or merge_soon.STARTED), contextlib.redirect_stdout(io.StringIO()):
            merge_soon.merge_soon(self.engine, self.cfg(), ["merge-soon"], locked)
        return self.merged

    def waiting_for_the_base(self):
        self.tick()
        self.update_lands()

    def test_the_merge_starts_within_a_minute_of_the_last_check(self):
        for behind in (1, 0):  # one updated early, and one that waits for the base alone
            with self.subTest(behind=behind):
                self.setUp()
                self.behind = behind
                self.tick()
                if behind:
                    self.update_lands()
                marked = []  # for a draft, the merge starts as it is marked ready
                self.tools.mark_ready = lambda work, url: (marked.append(self.now), self.tools.pr.update(isDraft=False))
                green = self.now + 400
                self.assertEqual(len(self.process({green: lambda: setattr(self, "tip", GREEN)})), 1)
                self.assertTrue(green <= marked[0] <= green + 60, marked[0] - green)

    def once(self, name, failed):
        """That read of GitHub fails the first time a turn at the lock makes it."""
        read, left = getattr(self.tools, name), [failed]

        def answer(*args, **how):
            if left and self.in_turn:
                raise left.pop()
            return read(*args, **how)

        setattr(self.tools, name, answer)
        return left

    def test_one_failed_read_as_the_checks_pass_delays_the_merge_by_one_look(self):
        for behind in (1, 0):  # one updated early, and one that waits for the base alone
            for name in ("pr_state", "checks", "timeline", "against_base", "open_threads", "required_checks", "mark_ready"):
                with self.subTest(name, behind=behind):
                    self.setUp()
                    self.behind, self.in_turn = behind, False
                    self.tick()
                    if behind:
                        self.update_lands()
                    left, marked = self.once(name, Offline("HTTP 502")), []
                    ready = self.tools.mark_ready
                    self.tools.mark_ready = lambda work, url: (ready(work, url), marked.append(self.now))
                    green = self.now + 400

                    def locked(work):
                        self.in_turn = True
                        work()
                        self.in_turn = False

                    self.assertEqual(len(self.process({green: lambda: setattr(self, "tip", GREEN)}, locked=locked)), 1)
                    self.assertEqual(left, [])
                    self.assertLessEqual(marked[0], green + 60)

    def test_a_fault_that_asking_again_wont_mend_is_left_to_the_tick(self):
        self.waiting_for_the_base()
        self.tip, self.now = GREEN, self.now + CI_SETTLE
        self.tools.timeline_events = ToolError("HTTP 403")
        turns = []
        self.process({self.now + 300: lambda: self.engine.store.write(MERGING, {})}, locked=lambda work: (turns.append(self.now), work()))
        self.assertEqual(len(turns), 1)

    def test_a_merge_that_github_took_and_could_not_confirm_is_recorded_before_the_next_pr_is_picked(self):
        self.other("DE-2", pr=TOP)
        self.waiting_for_the_base()
        self.tip, self.now = GREEN, self.now + CI_SETTLE
        states, seen = {URL: "OPEN", TOP: "OPEN"}, []
        read, unread = self.tools.pr_state, []

        def pr_state(url, fresh=False):
            if unread:
                raise unread.pop()
            return read(url, fresh) | {"state": states[url]}

        def merge(url, admin, sha):
            self.merged.append((url, sha))
            states[url] = "MERGED"
            unread.append(Offline("offline"))
            raise Offline("HTTP 502")

        self.tools.pr_state, self.tools.merge = pr_state, merge
        self.tools.behind = lambda url, base, head: 1  # GitHub goes on giving the tip from before the merge
        with mock.patch.object(merge_soon, "pick_next", lambda engine, cfg: seen.append(list(engine.store.read(BASES))) or True):
            self.process()
        self.assertEqual((self.merged, seen[0]), ([(URL, "u1")], [URL]))
        self.assertEqual(len(self.logged("merged_by_tick")), 1)

    def test_once_a_waiting_merge_goes_in_it_picks_the_next_pr_at_once(self):
        self.a_draft_each()
        self.other("DE-2", pr=TOP)
        self.tools.merge = lambda url, admin, sha: (self.merged.append((url, sha)), setattr(self, "tip", RUNNING))
        self.tick()
        self.update_lands()
        self.tools.checks = lambda url: ("u1", GREEN) if url == URL else ("a1", GREEN)
        against = self.tools.against_base
        self.tools.against_base = lambda url, head: against(url, head) | {"behind": 0 if url == URL else 1}
        self.tip = GREEN
        self.assertEqual(self.process({self.now + 200: lambda: self.engine.store.write(MERGING, {})}), [(URL, "u1")])  # TOP would wait on
        self.assertEqual(self.tools.updated, [(URL, "a1"), (TOP, "a1")])

    def test_it_makes_no_call_to_github_while_no_merge_waits(self):
        self.tools.checks = mock.Mock(side_effect=AssertionError)
        self.assertEqual(self.process(), [])

    def test_it_looks_at_most_once_every_20_seconds(self):
        self.waiting_for_the_base()
        self.now += CI_SETTLE
        with mock.patch.object(self.tools, "checks", wraps=self.tools.checks) as read:
            merge_soon.due(self.engine, self.cfg())
            self.now += merge_soon.EVERY - 1
            merge_soon.due(self.engine, self.cfg())
        self.assertEqual(read.call_count, 1)

    def test_a_second_process_does_nothing(self):
        self.waiting_for_the_base()
        self.tip = GREEN
        with sole(self.engine, merge_soon.ONLY):
            self.assertEqual(self.process(), [])

    def test_it_starts_no_merge_once_the_schedule_is_off_or_merge_has_left_act(self):
        for how in ({"schedule": "off"}, {"act": ("merge-finished",)}):
            with self.subTest(how=how):
                self.setUp()
                self.waiting_for_the_base()
                self.tip, self.now = GREEN, self.now + CI_SETTLE
                self.assertEqual(self.process(**how), [])
                self.assertIsNotNone(self.saved())

    def mistyped(self):
        cfg = self.cfg()
        cfg["repos"]["repo"]["second_check"] = ["Medium"]  # the word is `medium`
        self.cfg = lambda act=("merge-finished", "merge"): cfg

    def test_it_starts_no_merge_where_you_turn_merging_off_while_it_waits_for_the_lock(self):
        for how, change in (("schedule", lambda: setattr(self, "shown", "off")), ("act", lambda: setattr(self, "acts", ("merge-finished",))), ("config", self.mistyped)):
            with self.subTest(how):
                self.setUp()
                self.waiting_for_the_base()
                self.tip, self.now = GREEN, self.now + CI_SETTLE
                self.assertEqual(self.process(locked=lambda work: (change(), work())), [])
                self.assertEqual((self.saved() is not None, self.tools.pr["isDraft"]), (True, True))

    def test_it_starts_no_merge_on_a_config_that_other_commands_refuse_and_logs_why(self):
        wrong = {"operator": {"act": ["merge-finished", "merge"]}, "principal": {"name": ""}}
        for bad, why in ((lambda: setattr(self, "cfg", lambda act=None: tomllib.loads("a = ") if act else Process.cfg(self)), "Invalid value"), (self.mistyped, "second_check"), (lambda: setattr(self, "cfg", lambda act=(): {**Process.cfg(self), **wrong}), "principal.name")):
            with self.subTest(why):
                self.setUp()
                self.waiting_for_the_base()
                self.tip, self.now = GREEN, self.now + CI_SETTLE
                bad()
                self.assertEqual(self.process(), [])
                self.assertIn(why, self.logged("check_failed")[-1]["reason"])
                del self.cfg

    def test_an_error_at_the_lock_that_is_no_install_ends_it(self):
        self.waiting_for_the_base()
        self.tip = GREEN
        with self.assertRaisesRegex(ToolError, "stayed busy"):
            self.process(locked=mock.Mock(side_effect=ToolError("Workshop stayed busy")))
        self.restarted.assert_not_called()

    def test_the_next_pr_merges_once_github_gives_the_tip_with_the_last_merge(self):
        self.behind, self.tip, shown = 0, GREEN, ["old"]
        last = {"slug": "o/r", "branch": "main", "commit": "m1", "red": [], "at": self.now, "done": False, "repo": "repo", "files": []}
        self.engine.store.write(BASES, {"https://github.com/o/r/pull/1": last})
        self.tools.commit_sha = lambda repo, ref: shown[0]
        self.tools.behind = lambda url, base, head: int(head == "old")
        self.assertEqual(self.tick(), [])
        self.assertEqual(self.status(), ["unmerged repo/DE-1 the checks on main haven't all passed"])
        late, marked = self.now + 100, []
        self.tools.mark_ready = lambda work, url: (marked.append(self.now), self.tools.pr.update(isDraft=False))
        self.assertEqual(self.process({late: lambda: shown.__setitem__(0, "m1")}), [(URL, "a1")])
        self.assertTrue(late <= marked[0] <= late + 60, marked[0] - late)

    def test_on_old_code_it_starts_a_process_on_the_new_and_ends(self):
        self.waiting_for_the_base()
        self.assertEqual(self.process(commit="new"), [])
        self.restarted.assert_called_once_with("merge-soon")

    def test_a_tick_starts_the_merge_itself_between_two_runs(self):
        self.waiting_for_the_base()
        self.now += CI_SETTLE
        self.other("DE-2", pr="")
        made = []

        def turn(engine, found):
            made.append(len(self.merged))
            self.tip = GREEN

        self.engine.holds["kept"] = "for the tick to write"
        with mock.patch.object(tick, "_advance_one", turn), contextlib.redirect_stdout(io.StringIO()):
            self.engine.tools.begin_tick = lambda: None
            tick.advance_all(self.engine, partial(tick.between_runs, self.engine, self.cfg()))
        self.assertEqual(made, [0, 1])
        self.assertIn("kept", self.engine.holds)

    def a_clash_with_the_next(self):
        self.waiting_for_the_base()
        self.other("DE-2", pr=TOP)
        self.tools.pair_clashes, checks = ["docs/log.md"], self.tools.checks
        self.tools.checks = lambda url: ("c1", GREEN) if url == TOP else checks(url)
        self.now, self.tip = self.now + CI_SETTLE, GREEN

    def test_a_merge_between_two_runs_of_a_tick_names_the_pr_it_leaves_to_fix(self):
        self.a_clash_with_the_next()
        with mock.patch.object(merge_clash, "shared", return_value={}) as shared, contextlib.redirect_stdout(io.StringIO()):
            tick.between_runs(self.engine, self.cfg())
        self.assertEqual([(e["pr"], e["needs_fix"]) for e in self.logged("merged_by_tick")][:1], [(URL, [TOP])])
        self.assertEqual(shared.call_args.args[-1], 0)  # an older read can lack the checks that passed since

    def test_a_trial_that_breaks_is_logged_and_holds_no_merge(self):
        for part in ("consult", "settle"):
            with self.subTest(part=part):
                self.setUp()
                self.a_clash_with_the_next()
                with mock.patch.object(merge_clash, "shared", return_value={}), mock.patch.object(merge_clash, part, side_effect=ValueError("broken trial")), contextlib.redirect_stdout(io.StringIO()):
                    tick.between_runs(self.engine, self.cfg())
                self.assertEqual(self.merged[:1], [(URL, "u1")])
                self.assertIn("broken trial", " ".join(e["reason"] for e in self.logged("check_failed")))

    def test_it_starts_no_merge_where_you_turn_merging_off_during_the_trial_merges(self):
        changes = (("none", lambda: None), ("schedule", lambda: setattr(self, "shown", "off")), ("act", lambda: setattr(self, "acts", ("merge-finished",))), ("config", self.mistyped))
        for how, change in changes:
            with self.subTest(how):
                self.setUp()
                self.a_clash_with_the_next()
                files, tried = self.tools.pair_clashes, []
                self.tools.clashing_pair = lambda *args: (tried.append(how), change(), files)[-1]
                with mock.patch.object(merge_clash, "shared", return_value={}):
                    self.process()
                self.assertEqual(tried[:1], [how])
                self.assertEqual((self.merged[:1], self.saved() is None), ([(URL, "u1")], True) if how == "none" else ([], False))
                self.assertEqual(self.tools.pr["isDraft"], how != "none")

    def test_a_tick_that_leaves_a_merge_waiting_starts_the_process(self):
        self.tick()
        with mock.patch.object(merge_soon, "on_its_own") as started:
            merge_soon.tick_ended(self.engine, self.cfg())
            merge_soon.tick_ended(self.engine, self.cfg(act=("merge-finished",)))
        started.assert_called_once_with("merge-soon")

    def test_a_merge_by_a_command_starts_the_process(self):
        self.behind, self.tip = 0, GREEN
        with mock.patch.object(merge_soon, "on_its_own") as started:
            merge_soon.after_merge(self.engine, self.cfg())
            started.assert_not_called()
            self.tick()
            merge_soon.after_merge(self.engine, self.cfg())
        started.assert_called_once_with("merge-soon")

    def test_a_process_that_cant_start_is_logged_and_the_tick_goes_on(self):
        self.tick()
        with mock.patch.object(merge_soon, "on_its_own", side_effect=OSError("no workshop")):
            merge_soon.tick_ended(self.engine, self.cfg())
        self.assertIn("no workshop", self.logged("check_failed")[-1]["reason"])
        self.assertEqual(self.engine.store.read(DROPPED), {})


class AlwaysHolds(test_merge_by_tick.Lands):
    """Two PRs under random changes to their checks, threads, reviews, heads and the base."""

    def world(self):
        self.setUp()
        self.other("DE-2", pr=TOP)
        self.prs = {url: {"draft": True, "head": "a1", "checks": GREEN, "thread": 0, "review": "", "behind": 1, "merged": False, "updating": False} for url in (URL, TOP)}
        self.tip, self.pushes, self.tools.parented = RUNNING, set(), {}
        self.tools.pr_state = lambda url, fresh=False: {"state": "MERGED" if self.prs[url]["merged"] else "OPEN", "isDraft": self.prs[url]["draft"], "baseRefName": "main", "reviewDecision": self.prs[url]["review"]}
        self.tools.checks = lambda url: (self.prs[url]["head"], list(self.prs[url]["checks"]))
        self.tools.open_threads = lambda url: self.prs[url]["thread"]
        self.tools.against_base = lambda url, head: {"behind": self.prs[url]["behind"], "base": "base1", "branch": "main", "mergeable": "MERGEABLE", "files": [url], "theirs": None}
        self.tools.update_branch = lambda url, expected: self.prs[url].update(updating=True)
        self.tools.mark_ready, self.tools.merge = self.ready, self.land_it

    def passes_every_rule(self, url):
        pr = self.prs[url]
        self.assertEqual((self.tip, pr["checks"], pr["thread"], pr["review"]), (GREEN, GREEN, 0, ""), url)
        self.assertNotIn(pr["head"], self.pushes)

    def ready(self, work, url):
        self.passes_every_rule(url)
        self.prs[url]["draft"] = False
        self.readied += 1

    def land_it(self, url, admin, sha):
        self.passes_every_rule(url)
        self.assertEqual((sha, self.prs[url]["merged"]), (self.prs[url]["head"], False))
        self.prs[url]["merged"], self.tip, self.merges = True, RUNNING, self.merges + 1
        for pr in self.prs.values():
            pr["behind"] = 1

    def step(self, rand, number):
        url = rand.choice((URL, TOP))
        pr = self.prs[url]
        what = rand.choice(("tick", "tick", "tick", "base", "checks", "thread", "review", "lands", "lands", "push", "ends", "ends"))
        if what == "tick":
            self.now += CI_SETTLE
            with contextlib.redirect_stdout(io.StringIO()):
                finish_merges(self.engine, self.cfg())
                merge_by_tick.tick_ended(self.engine, self.cfg())
        elif what == "ends":
            before = self.merges
            self.now += CI_SETTLE
            with contextlib.redirect_stdout(io.StringIO()), mock.patch.object(merge_soon, "config", self.cfg), mock.patch.object(merge_soon, "on_its_own"):
                for run in rand.choices([run for run in self.engine.store.all() if run.pr], k=2):  # the same one twice, or both
                    merge_soon.run_ended(self.engine, run)
                for _ in range(2):
                    tick.between_runs(self.engine, self.cfg())
            self.at_ends += self.merges - before
        elif what == "base":
            self.tip = rand.choice((GREEN, GREEN, RUNNING, RED))
        elif what == "checks":
            pr["checks"] = rand.choice((GREEN, GREEN, RUNNING, RED))
        elif what == "thread":
            pr["thread"] = rand.choice((0, 0, 1))
        elif what == "review":
            pr["review"] = rand.choice(("", "", "CHANGES_REQUESTED"))
        elif what == "lands" and pr["updating"]:
            head = f"u{number}"
            self.tools.parented[head] = [pr["head"], "base1"]
            pr.update(head=head, updating=False, behind=0, checks=GREEN)
        elif what == "push" and rand.random() < 0.3:
            pr.update(head=f"x{number}", updating=False)
            self.pushes.add(pr["head"])

    def test_one_merge_waits_at_a_time_and_nothing_is_marked_ready_or_merged_unless_every_rule_passes(self):
        rand = random.Random(1374)
        self.merges = self.readied = self.at_ends = early = 0
        for trial in range(30):
            with self.subTest(trial=trial):
                self.world()
                for number in range(60):
                    self.step(rand, number)
                    waiting = self.engine.store.read(MERGING)
                    self.assertLessEqual(len(waiting), 1)
                    for url, entry in waiting.items():
                        if entry.get("draft") and not self.prs[url]["merged"]:
                            early += 1
                            self.assertTrue(self.prs[url]["draft"])
        self.assertTrue(self.merges and self.readied and self.at_ends and early, (self.merges, self.readied, self.at_ends, early))


for name in [name for name in dir(test_merge_by_tick.Lands) if name.startswith("test_")]:
    setattr(AlwaysHolds, name, None)
for name in [name for name in dir(test_merge_by_tick.Lands) if name.startswith("test_")]:
    setattr(Soon, name, None)  # its tests run in test_merge_by_tick.py
for name in [name for name in vars(Soon) if name.startswith("test_") and vars(Soon)[name]]:
    setattr(Process, name, None)


if __name__ == "__main__":
    unittest.main()
