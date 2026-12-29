"""Your retry of a second check stopped for changed hooks accepts them: features/second_check.md."""

import isolation  # noqa: F401
import hashlib
import json
import random
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import test_retry_hooks_person as person  # noqa: E402  modules, so their tests don't run again here
import test_second_check as checks  # noqa: E402
from fakes import HOOKS  # noqa: E402
from workshop.engine import hooks_of  # noqa: E402
from workshop.sources import Comment  # noqa: E402
from workshop.store import Unreadable  # noqa: E402

SHARED = ".claude/settings.json"
OTHER = person.SWAPPED
THIRD = '{"hooks": {"Stop": ["z"]}}'


def mark(settings):
    return hashlib.sha256(hooks_of(settings).encode()).hexdigest()


class Stopped(checks.Checks):
    """A second check, which the delivery run's own checkout doesn't share hooks with."""

    run_main = person.Stopped.run_main
    accepted = person.Stopped.accepted

    def setUp(self):
        super().setUp()
        (self.root / "config.toml").write_text(f'[repos.repo]\npath = "{self.root}"\n', encoding="utf-8")

    def check(self):
        (check,) = [run for run in self.checks() if not run.over]
        return check

    def head_hooks(self, settings):
        if settings is None:
            self.tools.files_at.pop(("HEAD", SHARED), None)
        else:
            self.tools.files_at[("HEAD", SHARED)] = settings

    def disk_hooks(self, work, settings):
        if settings is None:
            self.tools.files_on_disk.pop(Path(work) / SHARED, None)
        else:
            self.tools.files_on_disk[Path(work) / SHARED] = settings

    def stopped(self):
        self.delivery()
        self.head_hooks(HOOKS)  # after the delivery run is made, or that run stops first
        self.tick()
        check = self.check()
        self.assert_held(check, HOOKS)
        return check

    def assert_held(self, check, *hooks):
        self.assertEqual((check.stands, sorted(check.hooks_pending)), ("stop", sorted(map(mark, hooks))), check.reason)
        for settings in hooks:
            self.assertIn(mark(settings)[:32], check.reason)

    def assert_runs(self):
        check = self.check()
        self.assertEqual((check.stands, check.phase), ("working", "prompted"), check.reason)
        return check

    def yours(self):
        self.engine.retry(self.check(), accept_hooks=True)

    def next_check(self):
        started = len(self.tools.prompts)
        self.tick()
        check = self.check()
        if check.stands == "stop":
            self.assertEqual(len(self.tools.prompts), started)
        return check

    def audited(self):
        lines = (self.engine.store.root / "audit.jsonl").read_text(encoding="utf-8").splitlines()
        return [e["by"] for line in lines if (e := json.loads(line)).get("held_as", e["type"]) == "hooks_accepted"]


class Yours(Stopped):
    def test_your_retry_on_the_board_or_in_a_terminal_accepts_them_and_the_next_check_runs(self):
        for by, who in (("board", person.BOARD), ("terminal", person.TERMINAL)):
            with self.subTest(by):
                self.setUp()
                self.stopped()
                code, _, err = self.run_main("retry", "repo/check-DE-1", **who)
                self.assertEqual(code, 0, err)
                self.assertEqual(([e["hooks"] for e in self.accepted()], self.audited()), ([[mark(HOOKS)]], [by]))
                self.engine = self.fresh_engine()  # the tick is another process
                self.tick()
                self.assert_runs()

    def test_they_last_for_each_later_check_of_the_delivery_run(self):
        self.stopped()
        self.yours()
        self.tick()
        self.report(checks.NO_VERDICT)
        self.assertEqual(self.check().stands, "stop")
        self.yours()
        self.tick()
        self.assert_runs()
        self.report(checks.SAFE)
        self.tools.heads = ["two"]  # a new commit after a check that finished
        self.tick()
        self.assertEqual(self.assert_runs().start, "two")
        self.assertEqual(len(self.accepted()), 1)

    def test_of_two_sets_only_the_one_swapped_after_the_stop_stops_the_next_check(self):
        work = self.stopped().worktree
        self.disk_hooks(work, OTHER)
        self.engine.retry(self.check(), person=False)
        self.assert_held(self.next_check(), HOOKS, OTHER)
        self.disk_hooks(work, THIRD)
        self.yours()
        check = self.next_check()
        self.assert_held(check, THIRD)
        self.assertIn("The hooks changed since the last stop.", check.reason)

    def test_a_swap_before_a_retry_that_accepts_nothing_is_said_too(self):
        self.stopped()
        self.head_hooks(OTHER)
        self.engine.retry(self.check(), person=False)
        check = self.next_check()
        self.assert_held(check, OTHER)
        self.assertIn("The hooks changed since the last stop.", check.reason)

    def test_a_new_commit_with_the_same_hooks_runs_and_with_other_hooks_stops(self):
        for settings in (HOOKS, OTHER):
            with self.subTest(settings=settings):
                self.setUp()
                self.stopped()
                self.yours()
                self.tools.heads = ["two"]
                self.head_hooks(settings)
                check = self.next_check()
                self.assertEqual(check.start, "two")
                if settings == HOOKS:
                    self.assert_runs()
                    continue
                self.assert_held(check, OTHER)
                self.assertIn("The hooks changed since the last stop.", check.reason)


class Others(Stopped):
    def assert_nothing_accepted(self):
        check = self.next_check()
        self.assert_held(check, HOOKS)
        self.assertNotIn("changed since", check.reason)
        self.assertEqual((check.hooks_accepted, self.accepted()), ([], []))

    def test_the_principals_retry_accepts_none(self):
        self.stopped()
        code, _, err = self.run_main("retry", "repo/check-DE-1")
        self.assertEqual(code, 0, err)
        self.engine = self.fresh_engine()
        self.assert_nothing_accepted()

    def test_a_retry_in_a_comment_accepts_none(self):
        check = self.stopped()
        self.source.said = [Comment(self.now + 1, True, "you", f"{self.engine.command} retry")]
        self.engine.unblock(check)
        self.assertEqual(self.checks()[0].how, "dropped")
        self.source.said = []
        self.assert_nothing_accepted()

    def test_the_operators_retry_an_override_an_answer_and_a_resume_accept_none(self):
        ways = {
            "operator": lambda check: self.engine.retry(check, person=False),
            "override": self.engine_call("accept"),
            "answer": self.engine_call("answer", "Run it"),
            "resume": self.engine_call("resume", person=True),
        }
        for name, way in ways.items():
            with self.subTest(name):
                self.setUp()
                way(self.stopped())
                self.assert_nothing_accepted()

    def engine_call(self, name, *args, **kwargs):
        return lambda check: getattr(self.engine, name)(check, *args, **kwargs)  # late, as each subtest makes a new engine


class Faults(Stopped):
    def assert_still_stopped(self):
        check = self.check()
        self.assert_held(check, HOOKS)
        self.assertEqual((check.hooks_accepted, self.accepted()), ([], []))

    def test_with_the_delivery_runs_file_unread_the_retry_is_refused_and_accepts_none(self):
        check = self.stopped()
        path = self.engine.store.path("repo", "DE-1")
        saved = path.read_bytes()
        path.write_text("{", encoding="utf-8")
        with self.assertRaises(Unreadable):
            self.engine.retry(check, accept_hooks=True)
        path.write_bytes(saved)
        self.assert_still_stopped()

    def test_with_the_decision_log_unwritten_the_retry_fails_and_a_later_one_works(self):
        check = self.stopped()
        with mock.patch.object(self.engine.store, "decided", side_effect=OSError("disk full")), self.assertRaises(OSError):
            self.engine.retry(check, accept_hooks=True)
        self.assert_still_stopped()
        self.yours()
        self.tick()
        self.assert_runs()

    def test_a_check_ended_with_nothing_saved_stops_once_more_and_one_retry_clears_it(self):
        self.stopped()
        self.engine._drop(self.check(), "Ended with no hooks accepted.", person=False)
        run = self.run_()
        run.check_tried = ""
        self.engine.save(run)
        self.assert_held(self.next_check(), HOOKS)
        self.yours()
        self.tick()
        self.assert_runs()


class Restarted(Stopped):
    def restart_delivery(self):
        """Restarts the delivery run and takes it past its reviews again, with no changed hooks in the way."""
        head = self.tools.files_at.pop(("HEAD", SHARED), None)
        self.now += 1
        run = self.run_()
        self.engine.start("repo", "DE-1", self.root, run.base, run.pipeline, self.source, restart=True)
        verdicts = {"tasks": "VERDICT: READY\n", "build": "done", "ai-review": "VERDICT: PASS\n"}
        while (run := self.run_()).current and run.current["id"] in verdicts:
            self.finish_agent(run, run.step_agent or run.agent, run.current["id"], verdicts[run.current["id"]])
        run = self.run_()
        run.pr, run.cell, run.pushed, run.opened = checks.URL, "S-medium", self.tools.heads[0], False
        self.engine.save(run)
        self.head_hooks(head)

    def test_the_first_check_of_a_restarted_delivery_run_takes_over_none(self):
        self.stopped()
        self.yours()
        self.tick()
        self.report(checks.SAFE)
        self.tools.heads = ["two"]
        self.restart_delivery()
        check = self.next_check()
        self.assert_held(check, HOOKS)
        self.assertEqual(check.hooks_accepted, [])


class Rule(Stopped):
    """No checker agent starts over hooks that no retry of yours accepted, by full hash, whatever else happens."""

    restart_delivery = Restarted.restart_delivery
    OPS = ("tick",) * 6 + ("you",) * 5 + ("report",) * 3 + ("head",) * 2 + ("disk", "commit", "operator", "override", "answer", "resume", "restart")

    def test_over_many_runs(self):
        seen = {"started over accepted hooks": 0, "stopped": 0}
        for seed in range(40):
            with self.subTest(seed=seed):
                self.setUp()
                self.play(random.Random(seed), seen)
        self.assertTrue(all(seen.values()), seen)

    def play(self, chance, seen):
        work, restarted, accepted, done = self.stopped().worktree, 0.0, set(), []
        for _ in range(30):
            op = chance.choice(self.OPS)
            done.append(op)
            live = [run for run in self.checks() if not run.over]
            check = live[0] if live else None
            here = [s for s in (self.tools.files_at.get(("HEAD", SHARED)), self.tools.files_on_disk.get(Path(work) / SHARED)) if s]
            started = len(self.tools.prompts)
            if op == "tick":
                self.tick()
            elif op == "head":
                self.head_hooks(chance.choice((None, HOOKS, OTHER, THIRD)))
            elif op == "disk":
                self.disk_hooks(work, chance.choice((None, HOOKS, OTHER)))
            elif op == "commit":
                self.tools.heads = [f"commit-{len(done)}"]
            elif op == "restart":
                self.restart_delivery()
                restarted, accepted = self.now, set()
                continue  # its prompts are the delivery run's
            elif check is None:
                continue
            elif op == "report" and check.stands == "working":
                self.report(chance.choice((checks.SAFE, checks.NO_VERDICT)))
            elif check.stands != "stop":
                continue
            elif op == "you":
                if check.begun >= restarted:
                    accepted |= {mark(s) for s in here if mark(s)[:32] in check.reason}
                self.engine.retry(check, accept_hooks=True)
            elif op == "operator":
                self.engine.retry(check, person=False)
            elif op == "override":
                self.engine.accept(check)
            elif op == "answer":
                self.engine.answer(check, "Run it")
            elif op == "resume":
                self.engine.resume(check, person=True)
            now = [s for s in (self.tools.files_at.get(("HEAD", SHARED)), self.tools.files_on_disk.get(Path(work) / SHARED)) if s]
            if len(self.tools.prompts) > started:
                self.assertLessEqual({mark(s) for s in now}, accepted, done)
                seen["started over accepted hooks"] += bool(now)
            seen["stopped"] += any(run.stands == "stop" for run in self.checks() if not run.over)


if __name__ == "__main__":
    unittest.main()
