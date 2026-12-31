"""At `ci`, a run whose failed tests all fail on the base too waits for the base: features/red_base.md."""
import isolation  # noqa: F401
import contextlib
import io
import json
import random
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from workshop import tick  # noqa: E402
from workshop.engine_base import UPDATES  # noqa: E402
from workshop.features import red_base  # noqa: E402
from workshop.features.status import show_status  # noqa: E402
from workshop.shell import Offline, ToolError  # noqa: E402
from workshop.store import Run  # noqa: E402
from workshop.tools import Tools  # noqa: E402
import test_early_pr as early  # noqa: E402
import test_engine_keeping as keeping  # noqa: E402
from fakes import Case, FakeTools, to_draft  # noqa: E402

ACTIONS = "https://github.com/o/r/actions/runs"
# The case of 27 December: the test ran in part 2 on main and in part 3 on the PR.
TEST = "plugins/workshop/tests/test_config_reference.py::Page::test_every_table_the_scan_cannot_follow_is_listed"
OTHER = "plugins/workshop/tests/test_reason_code.py::EachPlace::test_each_stop_gives_a_code"
LINT = ["##[group]Run ./lint.sh", "docs/a.md: a line with an em-dash", "##[error]Process completed with exit code 1."]


def summed(results):
    """The step of the `test` job of this repo, which lists the result of each part."""
    said = 'echo "Results of the parts: $RESULTS"'
    return [f"##[group]Run {said}", f"\x1b[36;1m{said}\x1b[0m", '\x1b[36;1m[ "$RESULTS" = "success success success" ]\x1b[0m', "env:", f"  RESULTS: {results}", "##[endgroup]", f"Results of the parts: {results}", "##[error]Process completed with exit code 1."]


SUMMED = summed("success success failure")


def link(run, job):
    return f"{ACTIONS}/{run}/job/{job}"


def check(name, state, at):
    return {"name": name, "state": state, "link": at}


def log(job, step, lines, at="2026-12-27T09"):
    return "\ufeff" + "".join(f"{job}\t{step}\t{at}:04:{n % 60:02d}.1234567Z {line}\n" for n, line in enumerate(lines))


def pytest_lines(*names, count=None, seconds=500):
    return ["##[group]Run pytest", *(f"FAILED {name} - AssertionError: [] != [1]" for name in names), f"====== {len(names) if count is None else count} failed, 4843 passed, 1 skipped in {seconds}.00s (0:08:19) =======", "##[error]Process completed with exit code 1."]


def bats_lines(*failed, plan=None):
    rows = ["ok 1 starts", *(line for n, name in enumerate(failed, 2) for line in (f"not ok {n} {name}", "# (in test file tests/a.bats, line 5)", "#   `false' failed"))]
    return [f"1..{plan or len(failed) + 1}", *rows, "##[error]Process completed with exit code 1."]


class Held(Case):
    writes_notes = True
    at_ci, later = keeping.WorkItemCi.at_ci, keeping.WorkItemCi.later

    def setUp(self):
        super().setUp()
        self.tools.required = ["test"]
        self.on_base: dict = {}
        self.tools.commit_checks = self.read_checks

    def start(self, commands=None):
        return self.engine.start("repo", "DE-1", self.root, "main", to_draft("ci"), self.source, commands=commands)

    def read_checks(self, repo, sha):
        found = self.on_base.get(sha, [])
        if isinstance(found, Exception):
            raise found
        return list(found)

    def job(self, run, job, name, lines, step="workshop", state="FAILURE"):
        """A check, with the log of its job where it failed."""
        at = link(run, job)
        if lines is not None:
            self.tools.logs[at] = log(name, step, lines)
        return check(name, state, at)

    def base(self, *checks, sha="m1", under=()):
        self.tools.history = (sha, *under)
        self.tools.tips = {**self.tools.tips, "main": sha}
        self.on_base[sha] = list(checks)

    def base_red(self, *names, run=1, sha="m1", lines=None):
        self.base(self.job(run, run * 10 + 2, "workshop (2)", lines or pytest_lines(*names, seconds=412)), self.job(run, run * 10 + 9, "test", SUMMED, "every part passed"), sha=sha)

    def base_green(self, sha="m2"):
        self.base(check("workshop (2)", "SUCCESS", link(2, 22)), check("test", "SUCCESS", link(2, 29)), sha=sha)

    def pr_red(self, *names, lines=None, run=5):
        self.tools.ci = [self.job(run, run * 10 + 3, "workshop (3)", lines or pytest_lines(*names)), self.job(run, run * 10 + 9, "test", SUMMED, "every part passed")]

    def seen(self, run=None):
        return self.later(run or self.at_ci())

    def waiting(self, *names):
        run = self.at_ci()
        self.base_red(*(names or [TEST]))
        self.pr_red(*(names or [TEST]))
        run = self.later(run)
        self.assert_waits(run)
        return run

    def assert_waits(self, run):
        self.assertEqual((run.stands, run.current["id"], run.phase, run.waits_for_base), ("working", "ci", "pushed", True), run.reason)

    def assert_went_back(self, run):
        self.assertEqual((run.current["id"], run.loops.get("ci"), run.waits_for_base, run.red_base), ("build", 1, False, {}), run.reason)

    def assert_unread(self, run):
        self.assert_went_back(run)
        self.assertTrue([e for e in self.logged("check_failed") if "main" in e["reason"]])

    def logged(self, kind):
        return [e for e in self.engine.store.history() if e.get("held_as", e["type"]) == kind]

    def green_after(self, run, merge=True):
        """main turns green on a commit the branch lacks."""
        self.base_green()
        if merge:
            self.tools.absent = frozenset({"m2"})
            self.tools.merge_in = self.merged
        return self.later(run)

    def merged(self, work, commit):
        FakeTools.merge_in(self.tools, work, commit)
        self.tools.behind = 1  # the merge is a commit to push

    def saved(self, run):
        return json.loads(self.engine.store.path(run.repo, run.key).read_text(encoding="utf-8"))


class TheWait(Held):
    def test_a_test_that_fails_on_main_too_holds_the_run(self):
        run = self.at_ci()
        self.base_red(TEST)
        self.pr_red(TEST)
        loops, prompts = dict(run.loops), len(self.tools.prompts)
        run = self.later(run)
        self.assertEqual(run.current["id"], "ci", "a red main sent the run back to build")
        self.assert_waits(run)
        self.assertEqual((run.loops, len(self.tools.prompts)), (loops, prompts))
        self.assertEqual(run.held, f"Waits for main to be green. It fails there too: {TEST}.")
        self.assertEqual((run.reason_code, run.label), ("base", "held"))
        self.assertEqual([(e["reason"], e["tests"]) for e in self.logged("base_wait")], [(run.held, [TEST])])

    def test_status_names_the_first_test_counts_the_rest_and_gives_the_age(self):
        run = self.waiting(TEST, OTHER)
        self.now += 3 * 3600
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            show_status(self.engine, {})
        line = next(line for line in out.getvalue().splitlines() if "repo/DE-1" in line)
        self.assertEqual(line, f"held      repo/DE-1 ci Waits for main to be green. It fails there too: {TEST}, and 1 more. Held for 3h.")
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            show_status(self.engine, {}, True)
        found = next(one for one in json.loads(out.getvalue())["runs"] if one["key"] == "DE-1")
        self.assertEqual((found["held"], found["held_since"]), (run.held, run.held_since))

    def test_the_tick_merges_a_green_main_pushes_and_waits_for_the_new_checks(self):
        run = self.waiting()
        pushes = self.tools.pushes
        self.base_green()
        self.tools.absent, self.tools.merge_in = frozenset({"m2"}), self.merged
        self.now += 300
        tick.advance_all(self.engine)
        run = self.engine.store.load(run.repo, run.key)
        self.assertEqual((self.tools.merged_in, self.tools.pushes), (["m2"], pushes + 1))
        self.assertEqual((run.current["id"], run.phase, run.started_at, run.stands), ("ci", "pushed", self.now, "working"))
        self.assertEqual((run.red_base, run.held, run.held_since, run.reason_code, run.loops.get("ci", 0)), ({}, "", 0.0, "", 0))

    def test_the_same_test_failing_on_the_pr_alone_after_the_merge_goes_back(self):
        run = self.green_after(self.waiting())
        self.pr_red(TEST, run=6)
        self.assert_went_back(self.later(run))
        self.assertEqual(len(self.logged("base_wait")), 1)

    def test_a_wait_adds_no_round_starts_no_agent_and_climbs_no_rung(self):
        run = self.waiting()
        before = (dict(run.loops), dict(run.rungs), len(self.tools.prompts), len(self.tools.started))
        for _ in range(10):
            run = self.later(run)
            self.assert_waits(run)
        self.assertEqual((run.loops, run.rungs, len(self.tools.prompts), len(self.tools.started)), before)

    def test_two_looks_leave_the_same_run_one_event_and_no_push(self):
        run = self.waiting()
        saved, pushes, events = self.saved(run), self.tools.pushes, len(self.engine.store.history())
        run = self.later(self.later(run))
        self.assertEqual((self.saved(run), self.tools.pushes, len(self.engine.store.history()), len(self.logged("base_wait"))), (saved, pushes, events, 1))

    def test_each_log_is_read_once(self):
        run = self.waiting()
        for _ in range(3):
            run = self.later(run)
        self.assertEqual(sorted(self.tools.logs_read), sorted({link(5, 53), link(5, 59), link(1, 12), link(1, 19)}))

    def test_it_waits_past_the_time_limit_and_the_time_starts_afresh_after_the_merge(self):
        run = self.waiting()
        run = self.later(run, 61 * 60)
        self.assert_waits(run)
        run = self.green_after(run)
        self.assertEqual(run.started_at, self.now)
        self.tools.ci = [check("test", "IN_PROGRESS", link(6, 69))]
        run = self.later(run, 59 * 60)
        self.assertEqual((run.stands, run.current["id"]), ("working", "ci"))

    def test_it_takes_no_slot(self):
        from workshop.launch import running

        self.waiting()
        self.assertEqual(running(self.engine), [])

    def test_drop_ends_it(self):
        run = self.engine.drop(self.waiting())
        self.assertEqual((run.stands, run.how, run.held, run.red_base), ("finished", "dropped", "", {}))
        self.assertEqual(self.logged("limit"), [])

    def test_a_run_saved_without_the_field_loads_and_moves_on(self):
        run = self.at_ci()
        found = self.saved(run)
        del found["red_base"]
        self.engine.store.path(run.repo, run.key).write_text(json.dumps(found), encoding="utf-8")
        run = self.engine.store.load(run.repo, run.key)
        self.tools.ci = [check("test", "SUCCESS", link(5, 59))]
        self.assertEqual(self.later(run).stands, "finished")


class GreenMain(Held):
    def test_a_rerun_that_turned_main_green_reruns_the_failed_checks(self):
        run = self.waiting()
        pushes = self.tools.pushes
        self.base(check("test", "SUCCESS", link(1, 19)), sha="m1")
        run = self.later(run)
        self.assertEqual((self.tools.reruns, self.tools.pushes, getattr(self.tools, "merged_in", [])), ([[link(5, 53), link(5, 59)]], pushes, []))
        self.assertEqual((run.current["id"], run.phase, run.started_at, run.red_base), ("ci", "pushed", self.now, {}))

    def test_a_failure_after_that_rerun_goes_back(self):
        run = self.waiting()
        self.base(check("test", "SUCCESS", link(1, 19)), sha="m1")
        run = self.later(run)
        self.pr_red(TEST, run=6)
        self.assert_went_back(self.later(run))

    def test_it_waits_for_the_required_check_of_the_newest_commit(self):
        run = self.waiting()
        self.base(check("workshop (2)", "SUCCESS", link(2, 22)), check("test", "IN_PROGRESS", link(2, 29)), sha="m2", under=("m1",))
        self.assert_waits(self.later(run))

    def test_a_failed_read_leaves_the_wait_standing(self):
        run = self.waiting()
        for failed in (ToolError("HTTP 502"), Offline("no route")):
            self.base(sha="m2")
            self.on_base["m2"] = failed
            run = self.later(self.later(run))
            self.assert_waits(run)
        self.assertEqual(len([e for e in self.logged("check_failed") if "main" in e["reason"]]), 2)
        self.assert_waits(run)
        self.assertEqual(self.green_after(run).red_base, {})

    def test_a_tick_that_dies_after_the_merge_pushes_it_once(self):
        run = self.waiting()
        pushes = self.tools.pushes

        def dies(work, commit):
            self.merged(work, commit)
            raise KeyboardInterrupt

        self.base_green()
        self.tools.absent, self.tools.merge_in = frozenset({"m2"}), dies
        with self.assertRaises(KeyboardInterrupt):
            self.later(run)
        run = self.later(self.engine.store.load(run.repo, run.key))
        self.assertEqual((self.tools.merged_in, self.tools.pushes, self.tools.reruns), (["m2"], pushes + 1, []))
        self.assertEqual((run.current["id"], run.phase), ("ci", "pushed"))

    def test_someone_elses_push_or_a_closed_pr_stops_it_with_nothing_pushed(self):
        for why, change in (("push", {"ci_head": "theirs"}), ("closed", {"pr": {"state": "CLOSED"}})):
            with self.subTest(why=why):
                self.setUp()
                run = self.waiting()
                pushes = self.tools.pushes
                vars(self.tools).update(change)
                self.tools.ancestor = why != "push"
                run = self.green_after(run)
                self.assertEqual((run.stands, run.reason_code, self.tools.pushes, self.tools.reruns, run.red_base, run.held), ("stop", "changed", pushes, [], {}, ""))
                self.assertEqual(getattr(self.tools, "merged_in", []), [])

    def test_a_clash_takes_the_route_of_a_clash(self):
        for mergeable in ("CONFLICTING", "UNKNOWN"):
            with self.subTest(mergeable=mergeable):
                self.setUp()
                run = self.waiting()
                pushes = self.tools.pushes
                self.tools.mergeable, self.tools.merge_fails = mergeable, True
                self.base_green()
                self.tools.absent = frozenset({"m2"})
                run = self.later(run)
                self.assertEqual((run.stands, run.base_tip, run.clashes, self.tools.pushes, run.red_base, run.held), ("working", "m2", 1, pushes, {}, ""))
                self.assertNotEqual(run.current["id"], "ci")

    def test_a_pr_your_team_can_see_waits_for_your_go(self):
        run = self.waiting()
        pushes = self.tools.pushes
        self.tools.pr = {"isDraft": False}
        run = self.green_after(run)
        self.assertEqual((run.stands, self.tools.pushes), ("wait", pushes))
        self.engine.approve(run)
        self.assertEqual(self.tools.pushes, pushes + 1)


class GoesBack(Held):
    def judged(self, pr, base=None):
        run = self.at_ci()
        self.base_red(TEST, lines=base)
        self.pr_red(lines=pr)
        return self.later(run)

    def test_one_test_that_passes_on_main(self):
        self.assert_went_back(self.judged(pytest_lines(TEST, OTHER)))

    def test_a_green_main_reads_no_log(self):
        run = self.at_ci()
        self.base_green()
        self.pr_red(TEST)
        self.assert_went_back(self.later(run))
        self.assertEqual(self.tools.logs_read, [])

    def test_a_log_of_the_pr_that_cant_be_read(self):
        run = self.at_ci()
        self.base_red(TEST)
        self.pr_red(TEST)
        self.tools.logs[link(5, 53)] = ToolError("log not found")
        self.assert_unread(self.later(run))

    def test_a_log_of_main_that_cant_be_read(self):
        run = self.at_ci()
        self.base_red(TEST)
        self.pr_red(TEST)
        self.tools.logs[link(1, 12)] = ToolError("log not found")
        self.assert_unread(self.later(run))

    def test_an_empty_log(self):
        run = self.at_ci()
        self.base_red(TEST)
        self.pr_red(TEST)
        self.tools.logs[link(5, 59)] = self.tools.logs[link(1, 19)] = ""
        self.assert_unread(self.later(run))

    def test_no_commit_of_main_has_finished_checks(self):
        for checks in ((), (check("workshop (2)", "SUCCESS", link(1, 12)),)):
            with self.subTest(checks=checks):
                self.setUp()
                run = self.at_ci()
                self.base(*checks, under=("m0",) if checks else ())
                self.on_base["m0"] = [check("test", "IN_PROGRESS", link(4, 49))]
                self.pr_red(TEST)
                self.assert_unread(self.later(run))

    def test_a_log_in_another_format(self):
        self.assert_went_back(self.judged([f"--- FAIL: {TEST} (0.00s)", "FAIL", "##[error]Process completed with exit code 1."]))

    def test_a_log_cut_short(self):
        self.assert_unread(self.judged(pytest_lines(TEST)[:2]))

    def test_names_that_dont_add_up_to_the_count(self):
        self.assert_unread(self.judged(pytest_lines(TEST, count=2)))

    def test_a_count_of_errors(self):
        self.assert_unread(self.judged([f"ERROR {OTHER}", "====== 1 error in 3.00s ======="]))

    def test_a_bats_log_cut_short(self):
        self.assert_unread(self.judged(bats_lines("adds", plan=9), bats_lines("adds")))

    def test_a_run_stacked_on_another_pr(self):
        run = self.at_ci()
        self.engine.store.save(Run(repo=run.repo, key="DE-0", repo_path=run.repo_path, base="main", pipeline=run.pipeline, branch="workshop/de-0"))
        run.below = "DE-0"
        self.base_red(TEST)
        self.pr_red(TEST)
        self.assert_went_back(self.later(run))


class MainMoves(Held):
    """The base can change during the wait and stay red."""

    def test_one_test_that_passes_on_the_newest_main_ends_the_wait(self):
        run = self.waiting(TEST, OTHER)
        pushes = self.tools.pushes
        self.base_red(OTHER, run=2, sha="m2")
        run = self.later(run, 5 * 3600)
        self.assert_went_back(run)
        self.assertEqual((run.held, run.held_since, run.reason_code, self.tools.pushes, self.tools.reruns), ("", 0.0, "", pushes, []))
        self.assertEqual(sorted(self.tools.logs_read), sorted(link(*at) for at in ((5, 53), (5, 59), (1, 12), (1, 19), (2, 22), (2, 29))))

    def test_main_red_on_another_test_alone_ends_the_wait(self):
        run = self.waiting(TEST)
        self.base_red(OTHER, run=2, sha="m2")
        self.assert_went_back(self.later(run))

    def test_a_newer_main_with_the_same_failures_and_more_keeps_it(self):
        run = self.waiting(TEST)
        held = run.held_since
        self.base_red(OTHER, TEST, run=2, sha="m2")
        run = self.later(self.later(run))
        self.assert_waits(run)
        self.assertEqual((run.held_since, len(self.tools.logs_read), len(self.logged("base_wait"))), (held, 6, 1))
        self.assertEqual(self.green_after(run).red_base, {})

    def test_only_the_newest_commit_ends_the_wait_and_only_once_it_has_ended(self):
        for name in (TEST, OTHER):
            with self.subTest(name=name):
                self.setUp()
                run = self.waiting(TEST)
                self.base_red(name, run=2, sha="m2")
                self.base(check("test", "IN_PROGRESS", link(3, 39)), sha="m3", under=("m2", "m1"))
                run = self.later(run, 5 * 3600)
                self.assert_waits(run)
                self.base_red(OTHER, run=3, sha="m3")
                self.assert_went_back(self.later(run))

    def test_a_green_commit_under_one_that_runs_keeps_it(self):
        run = self.waiting(TEST)
        self.base_green()
        self.base(check("test", "IN_PROGRESS", link(3, 39)), sha="m3", under=("m2", "m1"))
        self.assert_waits(self.later(run))

    def test_a_newest_commit_with_no_checks_leaves_it_to_the_one_before(self):
        for under, waits in ((TEST, True), (OTHER, False)):
            with self.subTest(under=under):
                self.setUp()
                run = self.waiting(TEST)
                self.base_red(under, run=2, sha="m2")
                self.base(sha="m3", under=("m2", "m1"))
                run = self.later(run)
                self.assert_waits(run) if waits else self.assert_went_back(run)

    def test_a_commit_with_no_checks_over_one_that_runs_keeps_it(self):
        run = self.waiting(TEST)
        self.base(check("test", "IN_PROGRESS", link(2, 29)), sha="m2")
        self.base(sha="m3", under=("m2", "m1"))
        self.assert_waits(self.later(run, 5 * 3600))

    def test_a_green_main_under_a_commit_that_reports_nothing_more_is_merged_in(self):
        for why, newest in (("no checks", ()), ("no required check", (check("docs", "SUCCESS", link(3, 31)),))):
            with self.subTest(why=why):
                self.setUp()
                run = self.waiting(TEST)
                pushes = self.tools.pushes
                self.base_green("m2")
                self.base(*newest, sha="m3", under=("m2", "m1"))
                self.tools.absent, self.tools.merge_in = frozenset({"m3"}), self.merged
                run = self.later(run)
                self.assertEqual((self.tools.merged_in, self.tools.pushes, run.current["id"], run.red_base), (["m3"], pushes + 1, "ci", {}), run.reason)

    def test_a_cancelled_newest_commit_ends_it(self):
        run = self.waiting(TEST)
        self.base(check("test", "CANCELLED", link(2, 29)), sha="m2", under=("m1",))
        self.assert_went_back(self.later(run))

    def test_a_new_log_of_main_with_no_answer_in_it_ends_the_wait(self):
        run = self.waiting(TEST)
        self.base_red(run=2, sha="m2", lines=pytest_lines(TEST, count=2))
        self.assert_unread(self.later(run))

    def test_a_log_github_fails_to_give_is_asked_for_again(self):
        run = self.waiting(TEST)
        self.base_red(TEST, run=2, sha="m2")
        said, self.tools.logs[link(2, 22)] = self.tools.logs[link(2, 22)], ToolError("HTTP 502")
        run = self.later(self.later(run))
        self.assert_waits(run)
        self.tools.logs[link(2, 22)] = said
        self.assert_waits(self.later(run))

    def test_checks_you_reran_get_their_full_time(self):
        run = self.waiting(TEST)
        self.base_red(OTHER, run=2, sha="m2")
        self.tools.ci = [check("test", "IN_PROGRESS", link(6, 69))]
        run = self.later(run, 5 * 3600)
        self.assertEqual((run.stands, run.current["id"], run.waits_for_base), ("working", "ci", False), run.reason)


class Formats(Held):
    def judged(self, pr, base):
        run = self.at_ci()
        self.base_red(lines=base)
        self.pr_red(lines=pr)
        return self.later(run)

    def test_a_bats_test_that_fails_on_both_holds(self):
        run = self.judged(bats_lines("adds"), bats_lines("adds", "takes"))
        self.assert_waits(run)
        self.assertIn("tests/a.bats: adds", run.held)

    def no_test(self, ours, theirs, step="Lint", there="Lint", job="checks", named=TEST):
        """A job that names no test, red on both sides, beside a named test and the job that sums up the others."""
        self.setUp()
        run = self.at_ci()
        self.base(self.job(1, 11, job, theirs, there), self.job(1, 19, "test", summed("failure success success"), "every part passed"))
        self.tools.ci = [self.job(5, 51, "checks", ours, step), self.job(5, 59, "test", summed("failure failure success"), "every part passed")]
        if named:
            self.on_base["m1"].append(self.job(1, 12, "workshop (2)", pytest_lines(named)))
            self.tools.ci.append(self.job(5, 53, "workshop (3)", pytest_lines(named)))
        return self.later(run)

    def test_a_job_with_no_test_name_holds_beside_a_named_test_where_main_fails_it_at_the_same_step(self):
        for why, theirs in (("same words", LINT), ("other words", ["docs/b.md: too long", *LINT])):
            with self.subTest(why=why):
                run = self.no_test(LINT, theirs)
                self.assert_waits(run)
                self.assertEqual(run.held, f"Waits for main to be green. It fails there too: {TEST}.")

    def test_with_no_named_test_at_all_it_goes_back(self):
        self.assert_went_back(self.no_test(LINT, LINT, named=""))
        self.assertEqual(sorted(self.tools.logs_read), [link(5, 51), link(5, 59)])

    def test_a_job_with_no_test_name_goes_back_where_the_job_or_the_step_differs(self):
        for why, change in (("step", {"there": "free evals"}), ("job", {"job": "lint"})):
            with self.subTest(why=why):
                self.assert_went_back(self.no_test(LINT, LINT, **change))

    def test_a_job_with_no_test_name_goes_back_where_main_names_a_test_in_it(self):
        self.assert_went_back(self.no_test(["--- FAIL: TestAdds (0.00s)", LINT[-1]], pytest_lines(TEST)))

    def test_the_job_that_sums_up_the_others_holds_with_other_words_on_each_side(self):
        run = self.at_ci()
        self.base(self.job(1, 11, "bats", bats_lines("adds")), self.job(1, 12, "workshop (2)", pytest_lines(TEST)), self.job(1, 19, "test", summed("success failure failure"), "every part passed"))
        self.pr_red(TEST)
        self.assert_waits(self.later(run))

    def test_a_log_cut_short_before_any_name_is_not_read(self):
        for ours, theirs in ((LINT[:2], LINT), (LINT, LINT[:2])):
            with self.subTest(ours=len(ours)):
                self.assert_unread(self.no_test(ours, theirs))


class SubTests(unittest.TestCase):
    """The forms in which pytest names a failed `subTest`."""

    def read(self, *rows):
        from workshop.features.red_base import failed_tests

        return failed_tests([*rows, f"====== {len(rows)} failed, 3 passed in 3.00s ======="])

    def test_each_form_gives_the_name_of_its_test(self):
        for said in ("(<subtest>)", "[1]", "[[]]", "[a row] (i='1', at=[2])", "(text='a - b')", "(name=\"'x'\", who=\"{'via': 'board'}\")", "(at='tests/a.py::T')"):
            for end in ("", " - StopIteration", " - AssertionError: [1] b::c - d"):
                with self.subTest(said=said, end=end):
                    self.assertEqual(self.read(f"SUBFAILED{said} {TEST}{end}"), [TEST])

    def test_a_case_of_a_test_keeps_its_brackets(self):
        self.assertEqual(self.read("SUBFAILED[one] tests/a.py::test_b[x - y] - assert 0", "FAILED tests/a.py::test_b[x - y] - assert 0"), ["tests/a.py::test_b[x - y]"] * 2)

    def test_a_form_with_no_name_in_it_is_refused(self):
        for row in ("SUBFAILED[one] - assert 0", "SUBFAILED", "SUBFAILED[one] tests/a.py"):
            with self.subTest(row=row), self.assertRaises(ToolError):
                self.read(row)


class BatsFailures(unittest.TestCase):
    """The forms in which bats 1.13.0 says where a test failed."""

    def read(self, title, *notes):
        from workshop.features.red_base import failed_tests

        return failed_tests(["1..1", f"not ok 1 {title}", *notes, "#   `false' failed"])

    def test_each_form_gives_the_file_and_the_title(self):
        helper = "# (from function `boom' in file tests/helper.bash, line 1,"
        for title, notes in (
            ("in the test", ["# (in test file tests/a.bats, line 5)"]),
            ("in setup", ["# (from function `setup' in test file tests/a.bats, line 2)"]),
            ("setup_file failed", ["# (from function `setup_file' in test file tests/a.bats, line 1)"]),
            ("in a helper", [helper, "#  in test file tests/a.bats, line 14)"]),
            ("in a helper of teardown", [helper, "#  from function `teardown' in test file tests/a.bats, line 3)"]),
        ):
            with self.subTest(title=title):
                self.assertEqual(self.read(title, *notes), [f"tests/a.bats: {title}"])

    def test_a_failure_with_no_file_is_refused(self):
        for notes in ([], ["# bats_load_safe: Could not find '/repo/tests/nothere'[.bash]"], ["# (from function `boom' in file tests/helper.bash, line 1,"]):
            with self.subTest(notes=notes), self.assertRaises(ToolError):
                self.read("bats-gather-tests", *notes)


class WholeLogs(unittest.TestCase):
    """A job log with no step names, as `gh` can give it."""

    BEFORE = ["Worker ID: {a1}", "##[group]Run actions/checkout@v5", "Checked out", "##[group]Run pytest", "====== 9 passed in 1.00s ======="]

    def read(self, *lines):
        from workshop.features.red_base import failed_steps

        return failed_steps(log("test", "UNKNOWN STEP", lines))

    def test_the_tests_in_it_are_read(self):
        self.assertEqual(self.read(*self.BEFORE, *pytest_lines(TEST), "Post job cleanup."), [["UNKNOWN STEP", [TEST]]])
        self.assertEqual(self.read(*self.BEFORE, *SUMMED), [["UNKNOWN STEP", []]])

    def test_a_log_with_no_error_in_it_is_refused(self):
        with self.assertRaises(ToolError):
            self.read(*self.BEFORE)


class HostileLogs(unittest.TestCase):
    """The code under test writes the log, and the tick holds the lock while it reads. A pattern that slows with the square of a line takes minutes here."""

    LINES = {
        "file": '["FAILED " + "::" * 100_000 + " x"]',
        "sub-test": '["SUBFAILED[" + "] a" * 100_000]',
        "sub-test names": '["SUBFAILED[" + "] a::b[" * 100_000]',
        "sub-test file": '["SUBFAILED[] " + "::" * 100_000 + " x"]',
        "bats note": '["not ok 1 a", "# (" + "in test file a" * 100_000]',
        "bats function": '["not ok 1 a", "# (from function " + "in test file a, line 1" * 100_000]',
        "bats rows": '["not ok 1 a", "# (in test file a, line 1)"] * 100_000',
        "whole log": '["##[group]Run a", "##[error]b"] * 50_000',
    }

    def test_each_is_read_in_time(self):
        for why, lines in self.LINES.items():
            with self.subTest(why=why):
                code = f"from workshop.features.red_base import failed_steps\ntry:\n    failed_steps(''.join(f'a\\tUNKNOWN STEP\\t{{line}}\\n' for line in ['##[group]Run a', *{lines}, '##[error]b']))\nexcept RuntimeError:\n    pass"
                subprocess.run([sys.executable, "-c", code], cwd=Path(__file__).resolve().parents[1], check=True, timeout=30)

    def test_many_steps_on_both_sides_are_matched_in_time(self):
        code = "from workshop.features.red_base import _all_fail_there\nsteps = [('a', f'step {n}', []) for n in range(100_000)]\nassert _all_fail_there(steps, steps)"
        subprocess.run([sys.executable, "-c", code], cwd=Path(__file__).resolve().parents[1], check=True, timeout=30)


class WhichCommit(Held):
    def running_on_top(self, under):
        run = self.at_ci()
        self.base_red(under)
        self.on_base["m2"] = [check("test", "IN_PROGRESS", link(2, 29))]
        self.tools.history, self.tools.tips = ("m2", "m1"), {**self.tools.tips, "main": "m2"}
        self.pr_red(TEST)
        return self.later(run)

    def test_the_last_finished_commit_decides_while_the_newest_runs(self):
        self.assert_waits(self.running_on_top(TEST))

    def assert_looks_again(self, run):
        self.assertEqual((run.stands, run.current["id"], run.waits_for_base, run.loops.get("ci", 0)), ("working", "ci", False, 0), run.reason)

    def test_the_newest_has_its_say_where_that_commit_passed_the_test(self):
        for name in (TEST, OTHER):
            with self.subTest(name=name):
                self.setUp()
                run = self.running_on_top(OTHER)
                self.assert_looks_again(run)
                self.base_red(name, run=2, sha="m2")
                run = self.later(run)
                self.assert_waits(run) if name == TEST else self.assert_went_back(run)

    def test_at_the_time_limit_it_goes_back(self):
        self.assert_went_back(self.later(self.running_on_top(OTHER), 61 * 60))

    def over_a_green_commit(self, *newest):
        run = self.at_ci()
        self.base_green("m1")
        self.base(*newest, sha="m2", under=("m1",))
        self.pr_red(TEST)
        return self.later(run)

    def test_a_failure_on_the_newest_holds_while_another_run_of_it_goes(self):
        run = self.over_a_green_commit(self.job(3, 32, "workshop (2)", pytest_lines(TEST)), self.job(3, 39, "test", SUMMED, "every part passed"), check("slow", "IN_PROGRESS", link(4, 41)))
        self.assert_waits(run)

    def test_a_failure_in_a_run_that_still_goes_is_read_once_it_ends(self):
        failed = self.job(3, 32, "workshop (2)", pytest_lines(TEST))
        run = self.over_a_green_commit(failed, check("workshop (1)", "IN_PROGRESS", link(3, 31)))
        self.assert_looks_again(run)
        self.assertNotIn(link(3, 32), self.tools.logs_read)
        self.base(failed, check("workshop (1)", "SUCCESS", link(3, 31)), self.job(3, 39, "test", SUMMED, "every part passed"), sha="m2", under=("m1",))
        self.assert_waits(self.later(run))

    def test_a_newest_that_turns_green_sends_it_back(self):
        run = self.over_a_green_commit(check("test", "IN_PROGRESS", link(3, 39)))
        self.assert_looks_again(run)
        self.base_green("m2")
        self.assert_went_back(self.later(run))

    def under(self, newest, *before):
        """A red PR, where the newest commit of main has these checks and the one before it has those."""
        run = self.at_ci()
        self.base(*before)
        self.base(*newest, sha="m2", under=("m1",))
        self.pr_red(TEST)
        return self.later(run)

    def test_a_newest_with_no_checks_leaves_it_to_the_one_before(self):
        red = [self.job(1, 12, "workshop (2)", pytest_lines(TEST)), self.job(1, 19, "test", SUMMED, "every part passed")]
        self.assert_waits(self.under((), *red))

    def test_a_newest_with_no_checks_over_one_that_runs_is_looked_at_again(self):
        self.assert_looks_again(self.under((), check("test", "IN_PROGRESS", link(1, 19))))

    def test_a_newest_with_no_checks_over_a_green_one_sends_it_back(self):
        self.assert_went_back(self.under((), check("test", "SUCCESS", link(1, 19))))
        self.assertEqual(self.tools.logs_read, [])

    def test_a_cancelled_newest_has_ended_with_no_failed_test(self):
        red = [self.job(1, 12, "workshop (2)", pytest_lines(TEST)), self.job(1, 19, "test", SUMMED, "every part passed")]
        self.assert_went_back(self.under((check("workshop (2)", "CANCELLED", link(2, 22)), check("test", "CANCELLED", link(2, 29))), *red))

    def test_a_cancelled_check_beside_the_same_failures_holds(self):
        newest = [self.job(2, 22, "workshop (2)", pytest_lines(TEST)), self.job(2, 29, "test", SUMMED, "every part passed"), check("slow", "CANCELLED", link(2, 28))]
        self.assert_waits(self.under(newest, check("test", "SUCCESS", link(1, 19))))

    def test_a_newest_with_no_finished_commit_under_it_is_looked_at_again(self):
        run = self.at_ci()
        self.base(check("test", "IN_PROGRESS", link(1, 19)))
        self.pr_red(TEST)
        self.assert_looks_again(self.later(run))


class ChecksOfPrsAlone(Held):
    """The base requires a check that runs only on PRs, so no commit of the base has it."""

    def held(self, *required):
        self.setUp()
        self.tools.required = list(required)
        run = self.at_ci()
        self.base_red(TEST)
        self.pr_red(TEST)
        self.tools.ci += [check("pr-title", "SUCCESS", link(7, 71)), self.job(8, 81, "pr-tests", pytest_lines(TEST))]
        run = self.later(run)
        self.assert_waits(run)
        return run

    def test_the_run_waits_and_goes_on_once_main_is_green(self):
        for required in (("test", "pr-title"), ("pr-tests",)):
            with self.subTest(required=required):
                run = self.held(*required)
                pushes = self.tools.pushes
                self.assert_waits(self.later(run))
                run = self.green_after(run)
                self.assertEqual((self.tools.merged_in, self.tools.pushes, run.current["id"], run.red_base), (["m2"], pushes + 1, "ci", {}), run.reason)

    def test_the_other_required_checks_must_still_be_on_the_commit(self):
        run = self.held("test", "pr-title")
        self.base(check("docs", "SUCCESS", link(3, 31)), sha="m2", under=("m1",))
        self.assert_waits(self.later(run))

    def test_a_green_main_sends_it_back(self):
        run = self.at_ci()
        self.tools.required = ["test", "pr-title"]
        self.base_green()
        self.pr_red(TEST)
        self.assert_went_back(self.later(run))
        self.assertEqual(self.tools.logs_read, [])

    def test_a_check_that_an_older_commit_has_still_counts(self):
        run = self.at_ci()
        self.tools.required = ["test", "slow"]
        self.base_red(TEST)
        self.on_base["m0"] = [check("test", "SUCCESS", link(4, 49)), check("slow", "SUCCESS", link(4, 41))]
        self.tools.history = ("m1", "m0")
        self.pr_red(TEST)
        self.assert_went_back(self.later(run))


class BesideTheReviews(early.Early):
    """The checks beside the reviews ask the same of main, and start no wait: docs/reference/pipelines.md, The draft PR opens before the reviews."""

    job, base, base_red, pr_red, read_checks = Held.job, Held.base, Held.base_red, Held.pr_red, Held.read_checks
    SLOW = check("slow", "IN_PROGRESS", link(8, 81))

    def review(self, ours=(TEST,), theirs=(TEST,), security=False):
        self.setUp()
        self.tools.required, self.on_base, self.tools.commit_checks = ["test"], {}, self.read_checks
        self.to_review(security)
        self.base_red(*theirs)
        self.pr_red(*ours)

    def at_step(self):
        return self.at(), self.run_.loops.get("ci", 0), self.run_.waits_for_base

    def test_reviews_that_pass_go_on_and_ci_starts_the_wait(self):
        for security in (False, True):
            with self.subTest(security=security):
                self.review(security=security)
                self.says("ai-review", early.PASS)
                if security:
                    self.says("security", early.PASS)
                self.assertEqual(self.at_step(), ("pr-text", 0, False))
                self.assertEqual(self.logged("base_wait"), [])
                self.says("pr-text", early.READY)
                self.later()
                self.assertEqual((self.at_step(), self.builds), (("ci", 0, True), 1))
                self.assertEqual(len(self.tools.logs_read), 4)

    def reviewed_then_waits(self):
        self.review(security=True)
        self.says("ai-review", early.PASS)
        self.says("security", early.PASS)
        self.says("pr-text", early.READY)
        self.later()
        self.assertTrue(self.run_.waits_for_base, self.run_.reason)
        self.base(check("workshop (2)", "SUCCESS", link(2, 22)), check("test", "SUCCESS", link(2, 29)), sha="m2")

    def main_comes_in(self, act, asks=True):
        """What `act` does once main is green, in a repo that asks for an up-to-date branch or not, or whose rule can't be read."""
        seen, head = self.tools.tree, self.tools.head(None)

        def merged(work, commit):
            FakeTools.merge_in(self.tools, work, commit)
            self.tools.behind, self.tools.tree, self.tools.heads = 1, "with-main", ["merge"]

        self.tools.absent, self.tools.merge_in = frozenset({"m2"}), merged
        rule = {"side_effect": asks} if isinstance(asks, Exception) else {"return_value": asks}
        clone = {"commit_parents": lambda work, commit: {"merge": [head, "m2"]}.get(commit, []), "clean_merge": lambda *_: True, "carried": lambda work, tree, fork, tip: "with-main" if tree == seen else tree, "strict_rules": mock.Mock(**rule)}
        with mock.patch.multiple("workshop.features.early_update", **clone):
            act()
        self.assertEqual(self.tools.merged_in, ["m2"])

    def assert_unrecorded(self):
        self.assertEqual((self.logged("updated_early"), self.run_.base_merges, self.engine.store.read(UPDATES)), ([], [], {}))

    def test_after_the_wait_no_review_reads_again_where_the_repo_asks_for_an_up_to_date_branch(self):
        self.reviewed_then_waits()
        started = len(self.tools.started)
        self.main_comes_in(self.later)
        self.assertEqual((self.at(), self.run_.phase, len(self.tools.started)), ("ci", "pushed", started), self.run_.reason)
        self.assertEqual([(e["step"], e["base"]) for e in self.logged("updated_early")], [("ci", "m2")])

    def test_after_the_wait_the_reviews_start_again_where_a_push_would_get_no_update(self):
        cases = {
            "no rule asks": (False, lambda: None),
            "GitHub lists it in a stack": (True, lambda: setattr(self.tools, "stacked", True)),
            "a person's draft": (True, lambda: setattr(self.run_, "their_pr", self.run_.pr)),
            "no answer on the rule": (ToolError("HTTP 502"), lambda: None),
        }
        for why, (asks, arrange) in cases.items():
            with self.subTest(why):
                self.reviewed_then_waits()
                arrange()
                self.engine.save(self.run_)
                read = len(self.prompts("ai-review"))
                self.main_comes_in(self.later, asks)
                self.assertEqual((self.at(), len(self.prompts("ai-review"))), ("ai-review", read + 1), self.run_.reason)
                self.assert_unrecorded()
                self.assertEqual(["HTTP 502" in e["reason"] for e in self.logged("check_failed")], [True] if isinstance(asks, Exception) else [])

    def test_a_held_run_takes_a_green_main_in_with_no_record(self):
        self.reviewed_then_waits()
        self.run_.hold_reason = "wait"  # no working run can be saved as held, so the call is direct
        self.main_comes_in(lambda: red_base._take_in(self.engine, self.run_, Path(self.run_.worktree), "m2"))
        self.assert_unrecorded()

    def test_a_note_of_a_merge_never_made_puts_no_later_merge_on_record(self):
        self.reviewed_then_waits()
        self.run_.base_merges = [[self.tools.head(None), "m2", ""]]  # a tick died here, and the rule went after it
        self.engine.save(self.run_)
        self.main_comes_in(self.later, asks=False)
        self.assert_unrecorded()

    def test_findings_go_back_alone(self):
        for security in (False, True):
            with self.subTest(security=security):
                self.review(security=security)
                self.run_.loops["ci"] = 2  # a round of `ci` would stop the run here
                self.engine.save(self.run_)
                self.says("ai-review", early.BLOCKS)
                if security:
                    self.says("security", early.PASS)
                self.assertEqual((self.at_step(), self.run_.loops["ai-review"], self.run_.red_base), (("build", 2, False), 1, {}), self.run_.reason)
                self.assertNotIn("ci.md", self.told())

    def test_a_test_that_fails_on_the_pr_alone_goes_back(self):
        for said in (early.PASS, early.BLOCKS):
            with self.subTest(said=said[-10:]):
                self.review(ours=(TEST, OTHER))
                self.says("ai-review", said)
                self.assertEqual((self.at_step(), self.run_.red_base), (("build", 1, False), {}))
                self.assertIn(str(self.kept() / "ci.md") if said == early.BLOCKS else "CI is failing on", self.told())

    def test_a_red_job_that_names_no_test_goes_back_alone(self):
        self.review()
        for checks, run in ((self.on_base["m1"], 1), (self.tools.ci, 5)):
            checks[:] = [self.job(run, run * 10 + 1, "checks", LINT, "Lint")]
        self.tools.required = []
        self.says("ai-review", early.PASS)
        self.assertEqual(self.at_step(), ("build", 1, False))

    def test_a_log_that_cant_be_read_goes_back(self):
        self.review()
        self.tools.logs[link(1, 12)] = ToolError("log not found")
        self.says("ai-review", early.PASS)
        self.assertEqual(self.at_step(), ("build", 1, False))

    def test_a_main_that_still_runs_holds_findings_but_no_pass(self):
        for said, at in ((early.PASS, "pr-text"), (early.BLOCKS, "ai-review")):
            with self.subTest(at=at):
                self.review(theirs=(OTHER,))
                self.base(check("test", "IN_PROGRESS", link(2, 29)), sha="m2", under=("m1",))
                self.says("ai-review", said)
                self.later()
                self.assertEqual(self.at_step(), (at, 0, False))
        self.base_red(TEST, run=2, sha="m2")
        self.later()
        self.assertEqual((self.at_step(), len(self.prompts("ai-review"))), (("build", 0, False), 1))

    def test_findings_wait_for_main_no_longer_than_the_time_limit(self):
        self.review(theirs=(OTHER,))
        self.base(check("test", "IN_PROGRESS", link(2, 29)), sha="m2", under=("m1",))
        self.says("ai-review", early.BLOCKS)
        self.later(61 * 60)
        self.assertEqual(self.at_step(), ("build", 1, False))

    def test_a_pass_beside_checks_that_still_run_goes_on(self):
        self.review()
        self.tools.ci.append(self.SLOW)
        self.says("ai-review", early.PASS)
        self.assertEqual(self.at_step(), ("pr-text", 0, False))

    def test_no_answer_from_github_leaves_it_to_ci(self):
        self.review()
        self.on_base["m1"] = Offline("no route")
        self.says("ai-review", early.PASS)
        self.assertEqual(self.at_step(), ("pr-text", 0, False))


class StillRunning(Held):
    SLOW = check("slow", "IN_PROGRESS", link(8, 81))

    def judged(self, *names):
        run = self.at_ci()
        self.base_red(TEST)
        self.pr_red(*names)
        self.tools.ci.append(self.SLOW)
        return self.later(run)

    def test_it_waits_for_every_check_before_it_holds(self):
        run = self.later(self.judged(TEST))
        self.assertEqual((run.current["id"], run.waits_for_base, run.loops.get("ci", 0)), ("ci", False, 0))
        self.tools.ci[-1] = check("slow", "SUCCESS", link(8, 81))
        self.assert_waits(self.later(run))
        self.assertEqual(len(self.tools.logs_read), 4)

    def test_a_job_with_no_test_name_waits_for_the_checks_that_can_name_one(self):
        run = self.at_ci()
        self.tools.required = []
        lint = [self.job(at, at * 10 + 1, "checks", LINT, "Lint") for at in (1, 5)]
        self.base_red(TEST, run=2)
        self.on_base["m1"].append(lint[0])
        self.tools.ci = [lint[1], self.SLOW]
        run = self.later(run)
        self.assertEqual((run.current["id"], run.waits_for_base, run.loops.get("ci", 0)), ("ci", False, 0))
        self.tools.ci[1] = self.job(8, 81, "slow", pytest_lines(TEST))
        self.assert_waits(self.later(run))

    def test_a_failure_known_to_differ_goes_back_at_once(self):
        self.assert_went_back(self.judged(OTHER))

    def test_no_log_is_read_while_its_run_goes(self):
        run = self.at_ci()
        self.base_red(TEST)
        self.pr_red(TEST)
        self.tools.ci.append(check("slow", "IN_PROGRESS", link(5, 58)))
        self.assertEqual((self.later(run).current["id"], self.tools.logs_read), ("ci", []))

    def test_at_the_time_limit_it_goes_back(self):
        self.assert_went_back(self.later(self.judged(TEST), 61 * 60))


class TheReads(unittest.TestCase):
    PR = "https://github.com/o/r/pull/7"

    def test_a_log_is_read_by_the_job_in_the_link(self):
        with mock.patch("workshop.tools.run", return_value="log") as gh:
            self.assertEqual(Tools.failed_log(Tools.__new__(Tools), self.PR, link(5, 53)), "log")
        self.assertEqual(gh.call_args.args, ("gh", "run", "view", "--job", "53", "--log-failed", "--repo", "github.com/o/r"))

    def test_a_link_that_is_no_job_of_the_repo_is_refused(self):
        for other in ("", "https://ci.test/1", "https://github.com/o/else/actions/runs/5/job/6", f"{ACTIONS}/5"):
            with self.subTest(link=other), self.assertRaises(ToolError):
                Tools.failed_log(Tools.__new__(Tools), self.PR, other)

    def test_the_commits_of_a_branch_without_those_merged_into_it(self):
        with tempfile.TemporaryDirectory() as folder:
            git = lambda *args: subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", *args], cwd=folder, capture_output=True, text=True, check=True).stdout.strip()
            git("init", "-q", "-b", "main")
            git("commit", "-q", "--allow-empty", "-m", "one")
            git("checkout", "-q", "-b", "side")
            git("commit", "-q", "--allow-empty", "-m", "on the side")
            git("checkout", "-q", "main")
            git("merge", "-q", "--no-ff", "side", "-m", "two")
            found = Tools.first_parents(Tools.__new__(Tools), Path(folder), git("rev-parse", "HEAD"), 5)
            self.assertEqual(found, [git("rev-parse", "HEAD"), git("rev-parse", "HEAD~1")])


NAMES = [f"tests/test_{n}.py::T::test_{n}" for n in "abcd"]


class Rules(Held):
    """The two rules the task names, each on many runs made from a seed."""

    def scenario(self, seed):
        self.setUp()
        rng = random.Random(seed)
        pr, base = (rng.sample(NAMES, rng.randint(1, 3)) for _ in range(2))
        if rng.random() < 0.5:
            base = sorted({*base, *pr})
        run = self.at_ci()
        self.base_red(*base)
        self.pr_red(*pr)
        if slow := rng.random() < 0.3:
            self.tools.ci.append(check("slow", "IN_PROGRESS", link(8, 81)))
        self.pr, self.fails = set(pr), {"m1": set(base)}
        return rng, run, self.pr <= set(base), slow

    def passes_there(self):
        """Whether the newest commit of main passes a failed test of the PR. One that still runs, or can't be read, gives no answer."""
        newest = self.tools.history[0]
        return newest in self.fails and not self.pr <= self.fails[newest]

    def turn(self, rng, at):
        """main, as it is at the next tick."""
        what, under = rng.choice(["same", "same", "running", "broken", "moved"]), self.tools.history
        if what == "running":
            self.base(check("test", "IN_PROGRESS", link(9, at)), sha=f"n{at}", under=under)
        elif what == "broken":
            self.base(sha=f"b{at}", under=under)
            self.on_base[f"b{at}"] = ToolError("HTTP 502")
        elif what == "moved":
            names = rng.sample(NAMES, rng.randint(1, 3))
            names = names if rng.random() < 0.3 else sorted({*names, *self.pr})
            self.base_red(*names, run=20 + at, sha=f"r{at}")
            self.fails[f"r{at}"] = set(names)
        if "slow" in [c["name"] for c in self.tools.ci] and rng.random() < 0.4:
            self.tools.ci[-1] = check("slow", "SUCCESS", link(8, 81))

    def count(self, run):
        return dict(run.loops), dict(run.rungs), len(self.tools.prompts), len(self.tools.started)

    def test_a_wait_never_adds_a_round_starts_an_agent_or_climbs(self):
        for seed in range(40):
            with self.subTest(seed=seed):
                rng, run, held, slow = self.scenario(seed)
                before = self.count(run)
                run = self.later(run)
                if not held:
                    self.assertEqual(run.current["id"], "build")
                    continue
                self.assertEqual((run.current["id"], run.waits_for_base), ("ci", not slow))
                for at in range(6):
                    waited = run.waits_for_base
                    self.turn(rng, at)
                    run = self.later(run, rng.randint(1, 3000))
                    if waited:
                        self.assertEqual(run.current["id"], "build" if self.passes_there() else "ci")
                    if run.current["id"] != "ci":
                        break
                    self.assertEqual(self.count(run), before)

    def test_a_second_look_changes_nothing(self):
        for seed in range(40):
            with self.subTest(seed=seed):
                rng, run, _, _ = self.scenario(seed)
                for at in range(6):
                    run = self.later(run)
                    if run.current["id"] != "ci":
                        break
                    first = self.state(run)
                    self.now += rng.randint(0, 3000) if run.waits_for_base else 0
                    run = self.engine.advance(run)
                    self.assertEqual(self.state(run), first)
                    self.turn(rng, at)

    def state(self, run):
        return self.saved(run), len(self.engine.store.history()), self.tools.pushes, list(self.tools.reruns), len(self.tools.logs_read)


if __name__ == "__main__":
    unittest.main()
