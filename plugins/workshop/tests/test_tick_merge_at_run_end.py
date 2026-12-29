"""The end of a green run starts `merge-soon`, which picks its PR with no tick in between: features/merge_soon.md."""

import isolation  # noqa: F401
import collections
import contextlib
import io
import json
import random
import unittest
from functools import partial
from unittest import mock

import test_merge_soon
import test_second_ai_review
import test_second_check
from test_merge_by_tick import GREEN, RED, RUNNING, TOP, URL
from workshop import tick
from workshop.basewatch import LAG
from workshop.engine_base import CI_SETTLE, DROPPED, MERGING, WATCH
from workshop.features import merge_by_tick, merge_soon, merge_clash
from workshop.launch import MOVED
from workshop.merging import TICK_MERGE_LOCK, merge, sole
from workshop.pipeline import load
from workshop.shell import Offline, ToolError
from workshop.sources import PERMISSIONS
from workshop.stats import stats, stats_data


class Ends(test_merge_soon.Process):
    """A delivery run past its last step, whose PR is level with a green main."""

    def setUp(self):
        super().setUp()
        self.behind, self.tip, self.acts = 0, GREEN, ("merge-finished", "merge")
        self.at_its_end(self.run_)

    def at_its_end(self, run):
        run.stands, run.step, run.phase = "working", len(run.pipeline["steps"]), ""
        self.engine.save(run)
        return run

    def end(self, run=None, **how):
        """The run ends as the engine ends it. No tick runs."""
        self.began = mock.Mock(**how)
        with mock.patch.object(merge_soon, "config", lambda: self.cfg(act=self.acts)), mock.patch.object(merge_soon, "on_its_own", self.began), contextlib.redirect_stdout(io.StringIO()):
            return self.engine.advance(self.engine.store.load("repo", (run or self.run_).key))

    def asked(self):
        return bool(self.engine.store.read(merge_by_tick.LOOK))

    def two(self):
        self.a_draft_each()
        read = self.tools.pr_state
        self.tools.pr_state = lambda url, fresh=False: read(url, fresh) | ({"state": "MERGED"} if url in dict(self.merged) else {})
        self.tools.merge = lambda url, admin, sha: (self.merged.append((url, sha)), setattr(self, "tip", RUNNING))
        return self.at_its_end(self.other("DE-2", pr=TOP))

    def none_waits(self):
        for name in (MERGING, merge_by_tick.NEXT):
            self.engine.store.write(name, {})

    def test_a_run_that_ends_green_starts_the_process_and_that_merges_it(self):
        self.assertEqual(self.end().stands, "finished")
        self.began.assert_called_once_with("merge-soon")
        self.assertEqual(self.process(), [(URL, "a1")])
        self.assertEqual((len(self.logged("finished")), len(self.logged("merged_by_tick")), self.asked()), (1, 1, False))

    def test_a_ci_fix_that_goes_green_starts_the_process_too(self):
        self.change(stands="finished")
        fix = self.at_its_end(self.other("ci-9", fixing=True, worktree=""))
        self.assertEqual(self.end(fix).label, "green")
        self.began.assert_called_once_with("merge-soon")
        self.assertEqual(self.process(), [(URL, "a1")])

    def test_the_end_of_a_run_that_no_merge_can_wait_for_starts_nothing(self):
        for why, fields in (("a PR that merged", {"merged_by": "you"}), ("no PR", {"pr": ""}), ("a fix on a PR no run delivered", {"fixing": True, "worktree": ""})):
            with self.subTest(why):
                self.setUp()
                self.change(**fields)
                self.end()
                self.assertEqual((self.began.call_count, self.asked()), (0, False))

    def test_each_rule_that_stops_the_tick_stops_this_and_the_pr_merges_once_the_cause_goes(self):
        for why, stop, lift in (
            ("a high risk", lambda: setattr(self, "labels", ["size-s", "risk-high"]), lambda: setattr(self, "labels", ["size-s", "risk-low"])),
            ("release steps", lambda: self.tools.pr.update(body="## Release steps\n\n- Before the merge: refresh it.\n"), lambda: self.tools.pr.update(body="")),
            ("an order", lambda: self.change(merge_after="DE-7"), lambda: self.change(merge_after="")),
        ):
            for stopped in (True, False):
                with self.subTest(why, stopped=stopped):
                    self.setUp()
                    stop()
                    if not stopped:
                        lift()
                    self.end()
                    self.assertEqual(self.process(), [] if stopped else [(URL, "a1")])
                    self.assertEqual((self.tools.pr["isDraft"], self.asked()), (stopped, False))
                    if stopped and why == "an order":
                        self.assertEqual(self.status(), ["unmerged repo/DE-1 it merges only after: DE-7"])

    def test_a_held_pr_costs_one_pick_and_one_turn_at_the_lock(self):
        self.tools.open_threads = lambda url: 1
        self.end()
        turns = []
        with mock.patch.object(merge_soon, "pick_next", wraps=merge_soon.pick_next) as picked:
            self.process(locked=lambda work: (turns.append(1), work()))
        self.assertEqual((len(turns), picked.call_count, self.merged), (1, 1, []))

    def test_two_runs_that_end_together_start_one_merge_and_the_other_says_why_it_waits(self):
        second = self.two()
        self.end()
        self.end(second)
        self.process({self.now + 200: self.none_waits})
        self.assertEqual(self.merged, [(URL, "a1")])
        self.assertIn("unmerged repo/DE-2 the checks on main haven't all passed", self.status())

    def test_nothing_merges_while_a_check_on_main_is_red_or_running(self):
        for tip in (RED, RUNNING):
            with self.subTest(tip=tip[0]["state"]):
                self.setUp()
                self.tip = tip
                self.end()
                self.assertEqual(self.process({self.now + 200: self.none_waits}), [])
                self.assertTrue(self.tools.pr["isDraft"])

    def test_two_starts_for_one_end_give_one_merge(self):
        self.a_draft_each()
        self.end()
        self.process()
        self.process()
        self.assertEqual((self.merged, len(self.logged("merged_by_tick"))), ([(URL, "a1")], 1))

    def test_no_process_and_no_call_to_github_where_the_tick_may_not_merge(self):
        def allows_nothing():
            cfg = self.cfg()
            cfg["repos"]["repo"]["without_me"] = {}
            self.cfg = lambda act=(): cfg

        for why, change in (("no merge-finished", lambda: setattr(self, "acts", ("merge",))), ("no merge", lambda: setattr(self, "acts", ("merge-finished",))), ("the repo", allows_nothing)):
            with self.subTest(why):
                self.setUp()
                change()
                with mock.patch.object(merge_soon, "green_pr") as looked:
                    self.assertEqual(self.end().stands, "finished")
                self.assertEqual((self.began.call_count, self.asked(), looked.call_count), (0, False, 0))
                vars(self).pop("cfg", None)

    def test_no_config_starts_nothing_and_logs_nothing(self):
        with mock.patch.object(merge_soon, "on_its_own") as start, contextlib.redirect_stdout(io.StringIO()):
            self.engine.advance(self.run_)
        start.assert_not_called()
        self.assertEqual([e for e in self.logged("check_failed") if "merge_soon" in e["reason"]], [])

    def test_it_merges_nothing_where_the_schedule_or_the_config_stops_it_at_the_lock(self):
        for why, change in (("schedule", lambda: setattr(self, "shown", "off")), ("act", lambda: setattr(self, "acts", ("merge-finished",))), ("config", self.mistyped)):
            for late in (False, True):
                with self.subTest(why, late=late):
                    self.setUp()
                    self.end()
                    if late:
                        self.process(locked=lambda work: (change(), work()))
                    elif why == "config":
                        change()
                        self.process()
                    else:
                        self.process(**({"schedule": "off"} if why == "schedule" else {"act": ("merge-finished",)}))
                    self.assertEqual((self.merged, self.tools.pr["isDraft"]), ([], True))
                    vars(self).pop("cfg", None)

    def test_a_run_that_ends_as_another_process_works_is_picked_by_that_one(self):
        second = self.two()
        self.tools.open_threads = lambda url: int(url == URL)
        self.end()
        ended = []

        def locked(work):
            work()
            if not ended:
                ended.append(self.end(second))

        self.process(locked=locked)
        self.assertEqual(self.merged, [(TOP, "a1")])

    def test_a_run_that_ends_as_the_process_stops_gets_a_new_one(self):
        real = merge_soon.waiting

        def nothing_waits(engine):
            found = real(engine)
            self.end()  # after the process has read that nothing waits, so the start finds the lock taken
            return found

        with mock.patch.object(merge_soon, "asked", side_effect=[False, True]), mock.patch.object(merge_soon, "waiting", nothing_waits):
            self.process()
        self.restarted.assert_called_once_with("merge-soon")

    def test_a_process_that_died_leaves_the_pick_to_the_next_tick_and_blocks_and_repeats_nothing(self):
        self.a_draft_each()
        self.end()
        self.assertTrue(self.asked())
        self.assertEqual(self.tick(), [(URL, "a1")])
        self.assertFalse(self.asked())
        self.assertEqual(self.process(), [(URL, "a1")])

    def test_an_install_during_the_wait_for_the_lock_leaves_the_pick_to_the_new_code(self):
        self.end()

        def moved(work):
            merge_soon.code_commit.return_value = "new"
            raise ToolError(MOVED)

        self.assertEqual(self.process(locked=moved), [])
        self.restarted.assert_called_once_with("merge-soon")
        self.assertEqual(self.process(), [(URL, "a1")])

    def test_a_request_that_is_missing_empty_or_broken_is_none_and_the_tick_goes_on(self):
        for text in (None, "", "{", "[1]", "\udcff"):
            with self.subTest(text=text):
                self.setUp()
                self.change(stands="finished")
                path = self.engine.store.state_path(merge_by_tick.LOOK)
                if text is not None:
                    path.write_bytes(text.encode("utf-8", "surrogateescape"))
                with contextlib.redirect_stderr(io.StringIO()):
                    self.assertEqual(self.process(), [])
                    tick.between_runs(self.engine, self.cfg())
                self.assertEqual((self.merged, self.logged("check_failed")), ([], []))
                self.assertEqual(self.tick(), [(URL, "a1")])

    def test_a_process_that_cant_start_leaves_the_run_finished_and_the_pr_to_the_tick(self):
        self.assertEqual(self.end(side_effect=OSError("no workshop")).stands, "finished")
        self.assertIn("no workshop", self.logged("check_failed")[-1]["reason"])
        self.assertEqual(self.tick(), [(URL, "a1")])

    def test_a_request_that_cant_be_saved_leaves_the_run_finished(self):
        write = self.engine.store.write
        with mock.patch.object(self.engine.store, "write", lambda name, data: write(name, data) if name != merge_by_tick.LOOK else (_ for _ in ()).throw(OSError("disk full"))):
            self.assertEqual(self.end().stands, "finished")
        self.assertIn("disk full", self.logged("check_failed")[-1]["reason"])

    def test_where_github_fails_at_the_pick_the_pr_goes_in_later_with_no_notice(self):
        self.end()
        told = list(self.tools.notes)
        with mock.patch.object(self.tools, "pr_state", side_effect=Offline("HTTP 502")):
            self.assertEqual(self.process(), [])
        self.assertEqual((self.engine.store.load("repo", "DE-1").stands, self.tools.notes, self.engine.store.read(DROPPED)), ("finished", told, {}))
        self.assertEqual(self.tick(), [(URL, "a1")])
        self.assertEqual(self.tools.notes, told)

    def test_the_hourly_limit_ends_the_process_with_no_call_and_a_tick_picks_later(self):
        self.end()
        limit = mock.Mock(**{"held.return_value": True})
        with mock.patch.object(self.engine, "github_meter", return_value=limit), mock.patch.object(self.tools, "pr_state", side_effect=AssertionError):
            self.assertEqual(self.process(), [])
        self.restarted.assert_not_called()
        self.assertEqual(self.tick(), [(URL, "a1")])

    def test_a_pick_that_finds_the_landing_lock_taken_is_made_at_the_next_look(self):
        self.end()
        turns = []

        def locked(work):
            with sole(self.engine, TICK_MERGE_LOCK) if not turns else contextlib.nullcontext():
                work()
            turns.append(list(self.merged))

        self.process(locked=locked)
        self.assertEqual(turns[:2], [[], [(URL, "a1")]])

    def test_a_process_whose_pick_a_tick_made_reads_nothing_at_the_lock(self):
        self.tools.open_threads = lambda url: 1
        self.end()
        with mock.patch.object(merge_soon, "try_pairs") as tried:
            self.process(locked=lambda work: (self.tick(), work()))
        tried.assert_not_called()

    def test_where_the_run_ends_in_a_tick_the_tick_picks_it_before_the_next_run(self):
        second, made = self.at_its_end(self.other("DE-2", pr="")), []
        real = tick._advance_one

        def turn(engine, found):
            if found.key == second.key:
                made.append(list(self.merged))
            else:
                real(engine, found)

        self.engine.holds["kept"] = "for the tick to write"
        self.engine.tools.begin_tick = lambda: None
        with mock.patch.object(tick, "_advance_one", turn), mock.patch.object(merge_soon, "config", self.cfg), mock.patch.object(merge_soon, "on_its_own"), contextlib.redirect_stdout(io.StringIO()):
            tick.advance_all(self.engine, partial(tick.between_runs, self.engine, self.cfg()))
        self.assertEqual(made, [[(URL, "a1")]])
        self.assertIn("kept", self.engine.holds)

    def request(self):
        self.engine.store.write(merge_by_tick.LOOK, {"pr": URL, "at": self.now})

    def between(self):
        """The turn of the tick between two runs."""
        with contextlib.redirect_stdout(io.StringIO()):
            tick.between_runs(self.engine, self.cfg())

    def forty(self):
        """40 saved runs, two of them with a green PR, and a request for a pick."""
        second = self.two()
        second.stands = "finished"
        self.engine.save(second)
        self.change(stands="finished")
        for number in range(3, 41):
            self.other(f"DE-{number}", pr="", stands="working")
        self.assertEqual(len(self.engine.store.all()), 40)
        self.request()

    def all_runs(self, turn=lambda: None):
        """A pass of the tick over each saved run, with `turn` for the turn of the run."""
        self.engine.tools.begin_tick = lambda: None
        with mock.patch.object(tick, "_advance_one", lambda engine, found: turn()), contextlib.redirect_stdout(io.StringIO()):
            tick.advance_all(self.engine, partial(tick.between_runs, self.engine, self.cfg()))

    def counted(self):
        """Each call to GitHub from here on: the stand-in tools, the shared read of open PRs and the meter."""
        calls, self.limited = collections.Counter(), False

        def noted(name, answer):
            return lambda *args, **how: calls.update([name]) or answer(*args, **how)

        for name in dir(self.tools):
            if not name.startswith("_") and name not in ("cool", "begin_tick") and callable(real := getattr(self.tools, name)):
                setattr(self.tools, name, noted(name, real))
        meter = mock.Mock(**{"held.side_effect": noted("meter", lambda: self.limited)})
        for patch in (mock.patch.object(merge_clash, "shared", noted("shared", lambda *_: {})), mock.patch.object(self.engine, "github_meter", return_value=meter)):
            patch.start()
            self.addCleanup(patch.stop)
        return calls

    def raced(self):
        """A turn in which another process takes the landing lock between the check and the pick. Gives how often it tried."""
        with contextlib.ExitStack() as held, mock.patch.object(merge_soon, "try_pairs", side_effect=lambda *_: held.enter_context(sole(self.engine, TICK_MERGE_LOCK))) as tried:
            self.between()
        return tried.call_count

    def test_40_runs_read_nothing_while_another_process_has_the_landing_lock(self):
        self.forty()
        calls = self.counted()
        with sole(self.engine, TICK_MERGE_LOCK), mock.patch.object(merge_soon, "try_pairs", wraps=merge_soon.try_pairs) as tried:
            self.all_runs()
        self.assertEqual((calls, tried.call_count, self.merged, self.asked()), ({}, 0, [], True))

    def test_40_runs_and_a_free_lock_make_one_pick(self):
        self.forty()
        with mock.patch.object(merge_soon, "pick_next", wraps=merge_soon.pick_next) as picked:
            self.all_runs()
        self.assertEqual((picked.call_count, self.merged, self.asked()), (1, [(URL, "a1")], False))

    def test_a_taken_lock_means_no_read_and_no_change_however_often_it_looks(self):
        rand, calls, store = random.Random(1552), self.counted(), self.engine.store

        def saved():
            return {path: path.read_bytes() for path in store.root.rglob("*") if path.is_file()}

        def merges():
            entry = {"tick": rand.random() < 0.8, "since": self.now - rand.choice((0, CI_SETTLE, 10 * CI_SETTLE)), "from": "a1", "branch": "x", "fixing": rand.random() < 0.2, "fixed": ""}
            return rand.choice(({}, {URL: entry}, {TOP: entry}, {URL: entry | {"stack": {URL: "a1", TOP: "a1"}}}))

        with sole(self.engine, TICK_MERGE_LOCK), mock.patch.object(merge_soon, "try_pairs") as tried:
            for trial in range(200):
                request = rand.choice(("", "{", "[1]", "{}", json.dumps({"pr": URL, "at": self.now})))
                store.state_path(merge_by_tick.LOOK).write_text(request)
                store.write(MERGING, merges())
                store.write(merge_by_tick.NEXT, merges())
                self.engine.soon = rand.choice(({}, {"at": self.now}, {"tried": ({"pr": URL, "at": self.now}, self.now)}))
                self.now += rand.choice((-600, 0, merge_soon.EVERY - 1, merge_soon.EVERY, 600))
                self.limited = rand.random() < 0.3
                before, soon = saved(), dict(self.engine.soon)
                for _ in range(2):
                    self.between()
                    with self.subTest(trial=trial):
                        self.assertEqual((saved(), self.engine.soon, calls, tried.call_count), (before, soon, {}, 0))

    def test_a_waiting_merge_is_not_looked_at_until_the_lock_is_free_and_then_at_once(self):
        for name, behind in ((MERGING, 1), (merge_by_tick.NEXT, 0)):
            with self.subTest(name):
                self.setUp()
                self.change(stands="finished")
                self.behind, self.tip = behind, RUNNING
                self.tick()
                if behind:
                    self.update_lands()
                self.assertIn(URL, self.engine.store.read(name))
                self.now += CI_SETTLE
                calls = self.counted()
                with sole(self.engine, TICK_MERGE_LOCK):
                    self.between()
                self.assertEqual(calls, {})
                self.between()
                self.assertTrue(calls["checks"])

    def test_the_turn_after_the_holder_lets_go_picks(self):
        self.forty()
        seen = []
        with contextlib.ExitStack() as held:
            held.enter_context(sole(self.engine, TICK_MERGE_LOCK))

            def turn():
                seen.append(list(self.merged))
                if len(seen) == 20:
                    held.close()

            self.all_runs(turn)
        self.assertEqual((seen[19], seen[20], self.asked()), ([], [(URL, "a1")], False))

    def test_the_end_of_the_tick_picks_where_the_holder_lets_go_after_the_last_run(self):
        self.forty()
        with sole(self.engine, TICK_MERGE_LOCK):
            self.all_runs()
        self.assertEqual((self.tick(), self.asked()), ([(URL, "a1")], False))

    def test_a_request_that_stays_saved_is_tried_again_only_after_20_seconds(self):
        self.request()
        start = self.now
        for after, tries in ((0, 1), (0, 0), (merge_soon.EVERY - 1, 0), (merge_soon.EVERY, 1), (merge_soon.EVERY + 1, 0)):
            with self.subTest(after=after):
                self.now = start + after
                self.assertEqual((self.raced(), self.asked()), (tries, True))

    def test_a_run_that_ends_green_after_a_try_is_picked_at_once(self):
        self.request()
        self.assertEqual(self.raced(), 1)
        self.now += 1
        self.end()
        self.between()
        self.assertEqual((self.merged, self.asked()), ([(URL, "a1")], False))

    def test_a_waiting_merge_still_starts_at_its_own_look_soon_after_a_try(self):
        self.change(stands="finished")
        self.behind, self.tip = 1, RUNNING
        self.waiting_for_the_base()
        self.tip, self.now = RUNNING, self.now + CI_SETTLE
        self.between()  # its first look, which finds the base still running
        self.now += merge_soon.EVERY - 5
        self.request()
        self.assertEqual(self.raced(), 1)
        self.now, self.tip = self.now + 5, GREEN
        self.between()
        self.assertEqual(self.merged, [(URL, "u1")])

    def test_a_clock_that_moves_back_holds_the_try_and_the_end_of_the_tick_still_picks(self):
        self.change(stands="finished")
        self.request()
        self.assertEqual(self.raced(), 1)
        self.now -= 3600
        self.assertEqual(self.raced(), 0)
        self.assertEqual((self.tick(), self.asked()), ([(URL, "a1")], False))

    def test_a_lock_file_that_cant_be_opened_means_no_read_and_is_logged_once(self):
        self.forty()
        (self.engine.store.root / TICK_MERGE_LOCK).mkdir()
        calls, turns = self.counted(), []
        self.all_runs(lambda: turns.append(1))
        said = [e["reason"] for e in self.logged("check_failed") if TICK_MERGE_LOCK in e["reason"]]
        self.assertEqual((calls, len(turns), len(said), self.asked()), ({}, 40, 1, True))

    def test_a_run_that_ends_on_a_restack_is_timed_from_that_end(self):
        self.engine.store.event(self.run_, "finished", pr=URL)
        self.run_.pipeline["steps"].append({"id": "restack", "kind": "agent"})
        self.at_its_end(self.run_)
        self.assertEqual(self.end().stands, "finished")
        self.assertEqual(([e["pr"] for e in self.logged("restack_ended")], len(self.logged("finished"))), ([URL], 1))


class Watched(Ends):
    """The same PR in a repo with `watch` on, whose watch has begun. `sam` can write to the repo and `eve` can't."""

    def setUp(self):
        super().setUp()
        self.change(stands="finished", worktree="")
        PERMISSIONS.clear()
        self.addCleanup(PERMISSIONS.clear)
        for patch in (mock.patch("workshop.sources.run", side_effect=lambda *argv, **how: "write" if "/sam/" in argv[2] else "read"), mock.patch.object(tick, "begin_reply", self.reply_starts)):
            patch.start()
            self.addCleanup(patch.stop)
        self.watch()

    def cfg(self, act=("merge-finished", "merge")):
        cfg = super().cfg(act)
        cfg["repos"]["repo"]["watch"] = True
        return cfg

    def reply_starts(self, engine, cfg, url):
        self.answering = self.other("reply-9", stands="working", replying=True)

    def watch(self):
        """The look of a tick at each watched PR. Gives the key of each run that isn't finished."""
        with contextlib.redirect_stdout(io.StringIO()):
            tick.watch_prs(self.engine, self.cfg())
        return [run.key for run in self.engine.store.all() if run.stands != "finished"]

    def say(self, login="sam", number=1, **review):
        said = {"databaseId": number, "body": "Please don't merge yet.", "author": {"login": login, "__typename": "User"}} | review
        setattr(self.tools, "reviews_said" if review else "comments_said", [said])

    def fix(self):
        return self.at_its_end(self.other("ci-9", fixing=True, worktree=""))

    def review(self):
        """A second AI review of a1 that has passed and has yet to end."""
        run = self.at_its_end(self.other("rev-9", independent=True, read_head="a1", worktree="", pipeline=load("second-ai-review")))
        self.engine._report(run, run.pipeline["steps"][-1]).write_text(test_second_ai_review.CLEAN, encoding="utf-8")
        self.change(reviewed_by="rev-9", wants_review=True)
        return run

    def holds_until_the_watch_has_dealt_with_it(self, run):
        self.say()
        self.assertEqual(self.watch(), [run.key])  # no reply starts beside it
        with mock.patch.object(type(self.engine), "reviewer_report", return_value=(test_second_ai_review.CLEAN, "")):
            self.end(run)
        self.began.assert_called_once_with("merge-soon")
        self.assertEqual((self.process(), self.tools.pr["isDraft"]), ([], True))
        self.assertEqual(self.status(), ["unmerged repo/DE-1 the watch has yet to look at a comment on it"])
        self.watch()
        self.assertEqual(self.answering.key, "reply-9")
        self.assertEqual(self.tick(), [])
        self.assertEqual(self.status(), ["unmerged repo/DE-1 reply-9 isn't finished with it"])
        self.answering.stands, self.answering.replied = "finished", True
        self.engine.save(self.answering)
        self.assertEqual(self.tick(), [(URL, "a1")])

    def test_a_comment_made_while_a_ci_fix_runs_holds_the_merge_until_the_watch_has_dealt_with_it(self):
        self.holds_until_the_watch_has_dealt_with_it(self.fix())

    def test_a_comment_made_during_a_second_ai_review_holds_it_too(self):
        self.holds_until_the_watch_has_dealt_with_it(self.review())

    def test_a_tick_that_picks_between_two_runs_waits_too(self):
        fix = self.fix()
        self.say()
        self.end(fix)
        with contextlib.redirect_stdout(io.StringIO()):
            tick.between_runs(self.engine, self.cfg())
        self.assertEqual((self.merged, self.asked()), ([], False))

    def test_what_the_watch_never_answers_holds_nothing(self):
        def ended():
            self.say()
            self.engine.keep_watched(URL, self.engine.watched(URL) | {"ended": "days up"})

        def left_to_you():
            self.say()
            self.engine.keep_watched(URL, self.engine.watched(URL) | {"held": {"pr": "three tries"}})

        def not_begun():
            self.say()
            self.engine.store.write(WATCH, {})

        def off():
            self.say()
            self.cfg = partial(Ends.cfg, self)

        for why, said in (
            ("workshop's own, under your login", lambda: self.say("me")),
            ("one from a person who can't write", lambda: self.say("eve")),
            ("the text of an approval", lambda: self.say(state="APPROVED")),
            ("the watch has stopped", ended),
            ("the watch left the thread to you", left_to_you),
            ("made before the watch began", not_begun),
            ("the watch is off", off),
        ):
            with self.subTest(why):
                self.setUp()
                fix = self.fix()
                said()
                self.end(fix)
                self.assertEqual(self.process(), [(URL, "a1")])
                vars(self).pop("cfg", None)

    def test_comments_that_cant_be_read_hold_it_until_they_can(self):
        self.end(self.fix())
        with mock.patch.object(self.tools, "conversation", side_effect=ToolError("HTTP 403")):
            self.assertEqual(self.process(), [])
        self.assertEqual(self.status(), ["unmerged repo/DE-1 GitHub's comments for it can't be read: HTTP 403"])
        self.assertEqual(self.tick(), [(URL, "a1")])

    def merge_by(self, person):
        self.engine.person = person
        return merge(self.engine, self.cfg(), URL)

    def test_the_principals_own_merge_waits_for_the_watch_and_yours_does_not(self):
        self.say()
        with self.assertRaisesRegex(ToolError, "isn't merged: the watch has yet to look at a comment on it"):
            self.merge_by(person=False)
        self.assertEqual((self.merged, self.tools.pr["isDraft"]), ([], True))
        self.merge_by(person=True)
        self.assertFalse(self.tools.pr["isDraft"])

    def test_a_merge_of_the_principal_that_waits_for_checks_is_kept_over_a_comment(self):
        self.merge_by(person=False)
        self.say()
        self.assertEqual((self.finish(), list(self.engine.store.read(MERGING)), self.engine.store.read(DROPPED)), ([], [URL], {}))
        self.engine.keep_watched(URL, self.engine.watched(URL) | {"seen": [1]})
        self.assertEqual(self.finish(), [(URL, "a1")])

    def updated(self, person=None):
        """The PR has an update by workshop and waits for its checks. Another green PR is behind it in line."""
        second = self.two()
        second.stands = "finished"
        self.engine.save(second)
        self.watch()
        self.behind = 1
        self.tick() if person is None else self.merge_by(person)
        self.update_lands()
        self.tools.checks = lambda url: ("u1" if url == URL else "a1", GREEN)

    def goes_aside(self, why):
        self.assertEqual(self.finish(), [])
        if why:
            self.assertEqual(self.engine.holds[URL], why)
        self.assertEqual(self.tick(), [(TOP, "a1")])
        self.assertEqual(list(self.engine.store.read(MERGING)), [URL])
        self.tip = GREEN

    def merges_after_it(self):
        self.assertEqual(self.finish(), [(TOP, "a1")])  # main doesn't have the merge of the other one yet
        self.assertEqual(self.finish(after=LAG), [(TOP, "a1"), (URL, "u1")])

    def test_an_updated_pr_whose_reply_waits_for_you_lets_the_next_one_go_and_merges_after_it(self):
        self.updated()
        reply = self.other("reply-9", replying=True, worktree="")
        self.goes_aside("reply-9 isn't finished with it")
        reply.replied = True
        self.engine.save(reply)
        self.merges_after_it()

    def test_an_updated_pr_whose_comment_the_watch_cant_reach_lets_the_next_one_go(self):
        for person in (None, False):
            with self.subTest("the tick" if person is None else "the Principal"):
                self.setUp()
                self.updated(person)
                self.say()
                self.engine.keep_watched(TOP, self.engine.watched(TOP) | {"seen": [1]})  # the comment is on the first PR alone
                self.goes_aside("the watch has yet to look at a comment on it" if person is None else "")
                self.engine.keep_watched(URL, self.engine.watched(URL) | {"seen": [1]})
                self.merges_after_it()

    def test_a_merge_takes_its_turn_back_once_the_hold_clears(self):
        self.updated()
        self.say()
        self.engine.keep_watched(TOP, self.engine.watched(TOP) | {"seen": [1]})
        self.assertEqual(self.finish(), [])
        self.engine.keep_watched(URL, self.engine.watched(URL) | {"seen": [1]})
        self.tip = RUNNING
        self.assertEqual(self.finish(), [])
        self.assertEqual(self.tick(), [])
        self.assertIn("unmerged repo/DE-2 another merge in this repo goes first", self.status())

    def test_the_pick_leaves_a_saved_merge_alone(self):
        self.updated()
        self.say()
        self.engine.keep_watched(TOP, self.engine.watched(TOP) | {"seen": [1]})
        self.assertEqual(self.finish(), [])
        with mock.patch.object(merge_by_tick, "merge_turn", wraps=merge_by_tick.merge_turn) as looked:
            merge_by_tick.tick_ended(self.engine, self.cfg())
        self.assertEqual([call.args[2] for call in looked.call_args_list], [[TOP]])


class AfterACheck(test_second_check.Checks):
    """The second check of a delivered PR ends."""

    def end(self, text):
        self.delivery(stands="finished")
        self.github()
        self.tick()
        with mock.patch.object(merge_soon, "config", lambda: self.cfg), mock.patch.object(merge_soon, "on_its_own") as start:
            self.report(text)
        return start.call_count, bool(self.engine.store.read(merge_by_tick.LOOK))

    def test_a_safe_asks_for_the_look_and_a_not_safe_does_not(self):
        for text, wanted in ((test_second_check.SAFE, (1, True)), (test_second_check.NOT_SAFE, (0, False))):
            with self.subTest(text[-9:]):
                self.setUp()
                self.assertEqual(self.end(text), wanted)

    def test_the_pr_then_merges_with_no_tick(self):
        self.end(test_second_check.SAFE)
        merged = []
        self.tools.merge = lambda url, admin, sha: merged.append((url, sha))
        self.tools.mark_ready = lambda work, url: self.tools.pr.update(isDraft=False)
        self.engine.wait = lambda seconds: None
        with mock.patch("workshop.merging.repo_of", return_value=("repo", "9")), mock.patch("workshop.merging.merge_check", return_value=("", ["S-medium"])), mock.patch("workshop.without_me.merge_check", return_value=("", ["S-medium"])), mock.patch.object(merge_soon, "allowed_now", return_value=self.cfg), mock.patch.object(merge_soon, "try_pairs"), contextlib.redirect_stdout(io.StringIO()):
            merge_soon.merge_soon(self.engine, self.cfg, ["merge-soon"], lambda work: work())
        self.assertEqual(merged, [(test_second_check.URL, "one")])


class AfterAReview(test_second_ai_review.Review):
    """The second AI review of a PR ends, delivered or not."""

    def test_a_pass_asks_for_the_look_where_a_finished_run_delivered_the_pr(self):
        self.cfg |= {"operator": {"act": ["merge-finished", "merge"]}}
        self.cfg["repos"]["repo"]["without_me"] = {"merge": ["S-low"]}
        for text, stands, wanted in ((test_second_ai_review.CLEAN, "finished", 1), (test_second_ai_review.CLEAN, "working", 0), (test_second_ai_review.BLOCKED, "finished", 0)):
            with self.subTest(text[-9:], stands=stands):
                cfg = self.cfg
                self.setUp()
                self.cfg = cfg
                self.draft()
                self.tick()
                run = self.engine.store.load("repo", "DE-1")
                run.stands = stands
                self.engine.save(run)
                (review,) = self.reviews()
                with mock.patch.object(merge_soon, "config", lambda: cfg), mock.patch.object(merge_soon, "on_its_own") as start:
                    self.report(review, text)
                self.assertEqual(start.call_count, wanted)


class Figures(unittest.TestCase):
    def events(self, *minutes):
        """For each figure, a run that ended at 12:00 and merged that many minutes later."""
        found = []
        for number, after in enumerate(minutes):
            pr = f"https://github.com/o/r/pull/{number}"
            found += [self.event("finished", 0, pr, f"DE-{number}"), self.event("merged_by_tick", after, pr, f"DE-{number}")]
        return found

    def event(self, kind, minute, pr=URL, key="DE-1"):
        return {"type": kind, "at": f"2026-12-27T{12 + minute // 60:02}:{minute % 60:02}:00Z", "repo": "repo", "key": key, "pr": pr}

    def figure(self, events):
        return stats_data(events)["run_end_to_merge"]

    def test_the_middle_and_the_slowest_of_an_odd_and_an_even_count(self):
        for minutes, middle, line in (((3, 40, 5), 5.0, "median 5 min, slowest 40 min (3 merges)"), ((3, 40, 5, 8), 6.5, "median 6 min, slowest 40 min (4 merges)")):
            with self.subTest(minutes=minutes):
                events = self.events(*minutes)
                self.assertEqual(self.figure(events), {"median_minutes": middle, "slowest_minutes": 40.0, "merges": len(minutes)})
                self.assertIn(f"End of a run to its merge by the tick: {line}", stats(events))

    def test_no_such_merge_gives_no_line_and_null(self):
        for events in ([], [self.event("finished", 0)], [self.event("merged_by_tick", 5)], [self.event("finished", 9), self.event("merged_by_tick", 5)]):
            with self.subTest(events=[e["type"] for e in events]):
                self.assertIsNone(self.figure(events))
                self.assertNotIn("End of a run to its merge", stats(events))

    def test_a_run_that_ended_with_no_pr_is_left_out(self):
        events = [self.event("finished", 0, pr=""), self.event("merged_by_tick", 5, pr=""), *self.events(3)]
        self.assertEqual(self.figure(events), {"median_minutes": 3.0, "slowest_minutes": 3.0, "merges": 1})

    def test_the_time_runs_from_the_last_end_of_the_delivery_run_before_the_merge(self):
        events = [self.event("finished", 0), self.event("finished", 10), self.event("finished", 18, key="reply-9"), self.event("merged_by_tick", 20), self.event("finished", 25)]
        self.assertEqual(self.figure(events), {"median_minutes": 10.0, "slowest_minutes": 10.0, "merges": 1})

    def test_the_end_of_a_restack_starts_the_time_afresh(self):
        events = [self.event("finished", 0), self.event("restack_ended", 14), self.event("merged_by_tick", 20)]
        self.assertEqual(self.figure(events), {"median_minutes": 6.0, "slowest_minutes": 6.0, "merges": 1})


for base, made in ((Ends, Watched), (test_merge_soon.Process, Ends),(test_second_check.Checks, AfterACheck), (test_second_ai_review.Review, AfterAReview)):
    for name in [name for name in dir(base) if name.startswith("test_")]:
        setattr(made, name, vars(made).get(name))  # its tests run in its own file
del base, made  # pytest would collect both again


if __name__ == "__main__":
    unittest.main()
