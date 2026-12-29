"""The tick lets a waiting command go between two steps: docs/reference/commands.md, "When the tick lets go"."""

import isolation  # noqa: F401
import contextlib
import fcntl
import io
import os
import random
import sys
import time
import types
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from cli_patch import cli_patch  # noqa: E402
from fakes import Case, FakeWorkItems  # noqa: E402
from workshop import __main__ as cli  # noqa: E402
from workshop import launch, looks, merging, tick  # noqa: E402
from workshop.engine import Engine  # noqa: E402
from workshop.engine_base import CANCELLED, MERGING  # noqa: E402
from workshop.features import merge_by_tick  # noqa: E402
from workshop.pipeline import config  # noqa: E402
from workshop.store import TICK_HEALTH, Run  # noqa: E402
from workshop.tools import Tools  # noqa: E402

SEEDS = range(40)


class Ticks(Case):
    """A tick over slow fake runs on a fake clock. A command that waits runs as the tick sleeps in the line behind it."""

    def setUp(self):
        super().setUp()
        self.at, self.line, self.done, self.stuck = 0.0, [], [], False
        self.code = launch.STARTED
        self.store = self.engine.store
        self.state = self.store.root
        self.toml = self.root / "config.toml"
        self.write_config()
        clock = types.SimpleNamespace(monotonic=lambda: self.at, sleep=self.sleep, time=time.time, time_ns=time.time_ns)
        for patcher in (mock.patch.dict(os.environ, {"WORKSHOP_CONFIG": str(self.toml)}), mock.patch.object(launch, "time", clock), mock.patch.object(launch, "code_commit", lambda: self.code)):
            self.patch(patcher)
        self.cfg = config()
        self.work_items = FakeWorkItems()
        self.patch(mock.patch.object(tick, "make_source", lambda *a: self.work_items))
        self.patch(mock.patch.object(tick, "queue_held", lambda cfg: {}))
        self.patch(mock.patch.object(tick, "save_skipped"))  # it writes to the state folder of the machine

    def patch(self, patcher):
        made = patcher.start()
        self.addCleanup(patcher.stop)
        return made

    def write_config(self, top=""):
        self.toml.write_text(f'{top}\n[repos.repo]\npath = "{self.root}"\nsource = "github"\npipeline = "delivery"\n', encoding="utf-8")

    def sleep(self, seconds):
        if self.line and self.line[0][0].try_take():
            turn, act, keeps = self.line.pop(0)
            turn.leave()
            act()
            if keeps:
                self.stuck = True
            else:
                turn.release()
        elif self.stuck:  # time passes only as the tick waits for a lock that is kept
            self.at += seconds

    def command(self, name="command", act=lambda: None, keeps=False):
        """Another process that joins the line, and with `keeps` never lets go."""
        turn = launch.Turn(self.state)
        turn.join()
        self.addCleanup(turn.leave)
        self.addCleanup(turn.release)

        def run():
            self.done.append(name)
            act()

        self.line.append((turn, run, keeps))

    def slow(self, label, seconds=11, then=lambda: None):
        self.done.append(label)
        then()
        self.at += seconds

    def runs(self, *keys, **fields):
        for key in keys:
            self.store.save(Run("repo", key, str(self.root), "main", {"name": "p", "steps": []}, **{"stands": "finished"} | fields))

    def walk(self, seconds=11, asks=("1",), act=lambda: None):
        """Each turn in advance_all is slow, and a command joins during the turn of each run in `asks`."""

        def turn(run):
            self.slow(f"walk {run.key}", seconds, lambda: self.command(act=act) if run.key in asks else None)
            self.store.save(run)
            return run

        self.patch(mock.patch.object(self.engine, "end_if_merged", turn))

    def phase(self, name, act=lambda: None, seconds=11, asks=True):
        """A phase of the tick that is slow, with a command that joins during it."""
        self.patch(mock.patch.object(tick, name, lambda *a, **k: self.slow(name, seconds, lambda: self.command(act=act) if asks else None)))

    def records(self, name):
        self.patch(mock.patch.object(tick, name, lambda *a, **k: self.done.append(name)))

    def merges(self, *urls, **entry):
        self.store.write(MERGING, {url: {"since": 0, **entry} for url in urls})

    def slow_merges(self, asks=(), act=lambda: None, seconds=11):
        def finish(engine, cfg, url, pending):
            self.slow(f"merge {url}", seconds, lambda: self.command(act=act) if url in asks else None)

        self.patch(mock.patch.object(merging, "_finish_or_end", finish))

    def tick(self):
        """One tick with the lock. Returns its turn, and whether it got to its end."""
        turns = []

        def work():
            turns.append(launch.HOLDING[-1])
            tick.tick(self.engine, self.cfg, [])

        try:
            launch.locked(self.state, work, launch.TICK_WAIT, "tick")
        except BaseException as ended:
            self.assertEqual(type(ended).__name__, "Ended")
            return turns[0], False
        return turns[0], True


class SafePoints(Ticks):
    def test_a_command_runs_before_the_next_run_is_moved_on(self):
        self.runs("1", "2")
        self.walk()
        self.tick()
        self.assertEqual(self.done, ["walk 1", "command", "walk 2"])

    def test_a_command_runs_before_the_next_work_item_is_checked(self):
        self.runs("1", "2", pr="https://x.test/o/r/pull/1")
        self.patch(mock.patch.object(self.engine, "end_if_merged", lambda run: run))
        self.patch(mock.patch.object(self.engine, "land", lambda run: self.slow(f"land {run.key}", then=lambda: self.command() if run.key == "1" else None)))
        self.tick()
        self.assertEqual(self.done, ["land 1", "command", "land 2"])

    def test_a_command_runs_between_two_saved_merges(self):
        self.merges("a", "b")
        self.slow_merges(asks=("a",))
        self.tick()
        self.assertEqual(self.done, ["merge a", "command", "merge b"])

    def test_a_command_runs_between_two_phases(self):
        self.phase("check_approvals")
        self.records("finish_merges")
        self.tick()
        self.assertEqual(self.done, ["check_approvals", "command", "finish_merges"])

    def test_a_command_runs_right_before_the_work_items_start(self):
        self.phase("start_reviews")
        self.records("start_ready")
        self.tick()
        self.assertEqual(self.done, ["start_reviews", "command", "start_ready"])

    def test_no_pause_comes_before_ten_seconds(self):
        self.runs("1", "2")
        self.walk(seconds=9)
        self.patch(mock.patch.object(tick, "start_ready", lambda *a: None))
        turn, through = self.tick()
        self.assertEqual((self.done, turn.pauses, through), (["walk 1", "walk 2", "command"], 1, True))

    def test_the_ten_seconds_start_again_after_each_pause(self):
        self.runs("1", "2", "3", "4")

        def turn(run):
            self.slow(f"walk {run.key}", 11 if run.key == "1" else 9, lambda: self.command() if run.key in ("1", "2") else None)
            return run

        self.patch(mock.patch.object(self.engine, "end_if_merged", turn))
        self.tick()
        self.assertEqual(self.done, ["walk 1", "command", "walk 2", "walk 3", "command", "walk 4"])

    def test_the_ten_seconds_start_again_after_the_pause_in_a_merge(self):
        self.merges("a", "b")

        def finish(engine, cfg, url, pending):
            self.done.append(f"merge {url}")
            if url != "a":
                return
            self.at += 30
            with launch.unlocked():
                pass
            self.command()
            self.at += 9

        self.patch(mock.patch.object(merging, "_finish_or_end", finish))
        turn, _ = self.tick()
        self.assertEqual((self.done, turn.pauses), (["merge a", "merge b"], 1))

    def test_with_nothing_in_the_line_it_keeps_the_lock(self):
        self.runs("1", "2")
        self.walk(seconds=1000, asks=())
        turn, _ = self.tick()
        self.assertEqual((turn.pauses, turn.held), (0, 2000.0))

    def test_all_that_wait_go_before_the_tick_does(self):
        self.runs("1", "2")

        def turn(run):
            self.slow(f"walk {run.key}", then=lambda: [self.command("one"), self.command("two")] if run.key == "1" else None)
            return run

        self.patch(mock.patch.object(self.engine, "end_if_merged", turn))
        self.tick()
        self.assertEqual(self.done, ["walk 1", "one", "two", "walk 2"])

    def test_another_can_take_the_landing_lock_during_a_pause(self):
        free = []

        def take():
            with merging.sole(self.engine, merging.TICK_MERGE_LOCK) as mine:
                free.append(mine)

        self.merges("a", "b", tick=True)
        self.slow_merges(asks=("a",), act=take)
        self.tick()
        self.assertEqual(free, [True])

    def test_with_no_lock_held_a_tick_never_pauses(self):
        self.runs("1", "2")
        self.walk()
        tick.tick(self.engine, self.cfg, [])
        self.assertEqual(self.done, ["walk 1", "walk 2"])


class AfterAPause(Ticks):
    def answer(self, key):
        run = self.store.load("repo", key)
        run.reason = "answered"
        self.store.save(run)
        self.store.write(MERGING, self.store.read(MERGING) | {"new": {"since": 1}})

    def test_what_a_command_saved_is_still_there(self):
        self.runs("1", "2")
        self.walk(act=lambda: self.answer("2"))
        self.patch(mock.patch.object(merging, "_finish_or_end", lambda *a: None))
        self.tick()
        self.assertEqual((self.store.load("repo", "2").reason, list(self.store.read(MERGING))), ("answered", ["new"]))

    def test_a_merge_a_command_finished_is_left_alone(self):
        self.merges("a", "b", "c")
        self.slow_merges(asks=("a",), act=lambda: merging.drop(self.engine, "b"))
        self.tick()
        self.assertEqual(self.done, ["merge a", "command", "merge c"])

    def assert_skipped(self, done):
        self.assertEqual(self.done, done)
        self.assertEqual([e for e in self.store.history() if e["type"] == "check_failed"], [])

    def test_a_run_gone_in_the_pause_is_skipped_as_runs_move_on(self):
        self.runs("1", "2", "3")
        self.walk(act=lambda: self.store.path("repo", "2").unlink())
        with contextlib.redirect_stdout(io.StringIO()) as out:
            self.tick()
        self.assertNotIn("repo/2", out.getvalue())
        self.assert_skipped(["walk 1", "command", "walk 3"])

    def test_a_run_gone_in_the_pause_is_skipped_as_work_items_are_checked(self):
        self.runs("1", "2", "3", pr="https://x.test/o/r/pull/1")
        self.patch(mock.patch.object(self.engine, "end_if_merged", lambda run: run))
        gone = lambda: self.store.path("repo", "2").unlink()
        self.patch(mock.patch.object(self.engine, "land", lambda run: self.slow(f"land {run.key}", then=lambda: self.command(act=gone) if run.key == "1" else None)))
        self.tick()
        self.assert_skipped(["land 1", "command", "land 3"])

    def test_no_github_read_from_before_the_pause_is_used(self):
        seen = []
        self.tools.cool = types.MethodType(Tools.cool, self.tools)

        def before():
            Tools._seed(self.tools, {"state": "OPEN"}, "pr_state", "u")
            self.engine.looks["open_stack", "u"] = []

        self.patch(mock.patch.object(tick, "check_approvals", lambda engine: self.slow("check_approvals", then=lambda: (before(), self.command()))))
        self.patch(mock.patch.object(tick, "finish_merges", lambda *a: seen.append((Tools._warmed(self.tools, "pr_state", "u"), dict(self.engine.looks)))))
        self.tick()
        self.assertEqual(seen, [(None, {})])

    def test_a_reason_for_a_merge_that_changed_is_dropped(self):
        saved = []
        self.merges("top", stack={"low": "1", "top": "2"})

        def reasons():
            self.engine.holds.update(dict.fromkeys(("low", "top", "other", "gone"), "old"))
            self.command(act=lambda: (merging.drop(self.engine, "top"), self.store.write(CANCELLED, {"gone": "you cancelled"})))

        self.patch(mock.patch.object(tick, "check_approvals", lambda engine: self.slow("check_approvals", then=reasons)))
        self.patch(mock.patch.object(tick, "finish_merges", lambda *a: saved.append(sorted(self.engine.holds))))
        self.tick()
        self.assertEqual(saved, [["other"]])

    def test_the_last_free_slot_is_not_used_twice(self):
        self.write_config(top="max_active = 1")
        self.cfg = config()
        self.work_items.queue = ["DE-9"]
        begin = self.patch(mock.patch.object(tick, "begin"))
        self.phase("start_reviews", act=lambda: self.runs("taken", stands="working"))
        self.tick()
        self.assertIn("command", self.done)
        begin.assert_not_called()


class Ends(Ticks):
    def setUp(self):
        super().setUp()
        self.started = self.patch(mock.patch.object(tick, "start_ready"))
        self.merging = self.patch(mock.patch.object(tick, "finish_merges"))
        self.hooks = self.patch(mock.patch.object(merge_by_tick, "tick_ended"))

    def ends(self, act):
        self.phase("check_approvals", act=act)
        with contextlib.redirect_stdout(io.StringIO()) as out:
            turn, through = self.tick()
        self.assertEqual(out.getvalue(), "")
        self.assertFalse(through)
        self.assertEqual((self.started.call_count, self.merging.call_count, self.hooks.call_count), (0, 0, 0))
        self.assertEqual([e for e in self.store.history() if e["type"] == "check_failed"], [])

    def test_new_code_ends_it(self):
        self.ends(lambda: setattr(self, "code", "new"))

    def test_a_config_that_says_something_else_ends_it(self):
        self.ends(lambda: self.write_config(top="max_active = 5"))

    def test_a_config_that_cannot_be_read_ends_it(self):
        self.ends(lambda: self.toml.write_text("[", encoding="utf-8"))

    def test_a_config_saved_with_no_change_ends_nothing(self):
        self.phase("check_approvals", act=self.write_config)
        self.assertTrue(self.tick()[1])
        self.assertEqual(self.started.call_count, 1)

    def test_a_lock_that_stays_busy_ends_it(self):
        self.patch(mock.patch.object(tick, "check_approvals", lambda engine: self.slow("check_approvals", then=lambda: self.command(keeps=True))))
        turn, through = self.tick()
        self.assertEqual((through, self.started.call_count, self.hooks.call_count), (False, 0, 0))
        self.assertGreaterEqual(turn.waited, launch.TICK_WAIT)

    def test_a_pause_between_starts_and_sweeps_runs_no_hook(self):
        self.started.side_effect = lambda *a: self.slow("start_ready", then=lambda: self.command(act=lambda: setattr(self, "code", "new")))
        sweeps = self.patch(mock.patch.object(tick, "start_sweeps"))
        self.assertFalse(self.tick()[1])
        self.assertEqual((sweeps.call_count, self.hooks.call_count), (0, 0))


class TimedTick(Ticks):
    """The whole of a tick, with what it does outside the lock stood in."""

    def setUp(self):
        super().setUp()
        self.found = [("", "one", "feature", {}), ("", "two", "feature", {})]
        for name in ("read_limits", "warm_work_items", "check_chat", "start_ready"):
            self.patch(cli_patch(name))
        self.patch(cli_patch("name_check", return_value=False))
        self.patch(cli_patch("warm_watched", return_value={}))
        self.patch(cli_patch("open_health", return_value=({}, "")))
        self.patch(cli_patch("consult_operator", return_value=self.found))
        self.outside = {name: self.patch(mock.patch.object(tick, name)) for name in ("poll", "sync_checkouts", "score")}
        self.settled = []
        real = tick.features.having
        module = types.SimpleNamespace(settle=lambda engine, found: self.settled.append(found))
        self.after = {hook: mock.Mock() for hook in ("tick_done", "tick_last")}

        def having(hook):
            if hook == "settle":
                return {"one": module, "two": module}
            if hook in self.after:
                return {"fake": types.SimpleNamespace(**{hook: self.after[hook]})}
            return real(hook)

        self.patch(mock.patch.object(tick.features, "having", having))

    def timed(self):
        with contextlib.redirect_stdout(io.StringIO()) as out:
            tick.timed_tick(self.engine, self.cfg, self.state)
        return out.getvalue().splitlines()

    def saved_looks(self):
        return [look["key"] for look in looks.saved(self.engine)]

    def counted(self):
        return [e["looks"] for e in self.store.history() if e["type"] == "looks_saved"]

    def test_the_log_gives_the_longest_hold_the_pauses_and_the_total(self):
        self.runs("1", "2")
        self.walk()
        said = self.timed()
        self.assertEqual(len(said), 1)
        self.assertRegex(said[0], r"^Held the lock for 22\.0s, after a wait of 0\.0s for it\. Longest hold: 11\.0s \(advance_all 11\.0s, .*wrap_up 0\.0s\)\. Pauses: 1$")
        self.assertIn("good", self.store.read(TICK_HEALTH))

    def parts(self, said):
        return said[0].partition(" (")[2].partition(").")[0].split(", ")

    def takes(self, owner, name, seconds):
        real = getattr(owner, name)

        def slow(*a, **k):
            self.at += seconds
            return real(*a, **k)

        self.patch(mock.patch.object(owner, name, slow))

    def held_events(self):
        return [(e["repo"], e["key"], e["seconds"], list(e["parts"].items())) for e in self.store.history() if e["type"] == "lock_held"]

    def test_a_hold_over_several_parts_lists_them_the_longest_first_with_the_first_and_last(self):
        self.takes(tick.looks, "taken", 2)
        self.takes(tick.workstream_lead, "collect", 3)
        self.phase("resume_answers", seconds=1, asks=False)
        self.phase("restack_all", seconds=5, asks=False)
        said = self.timed()
        self.assertEqual(self.parts(said)[:4], ["restack_all 5.0s", "wrap_up 3.0s", "setup 2.0s", "resume_answers 1.0s"])
        self.assertIn("Longest hold: 11.0s", said[0])
        self.assertIn("forget_updates 0.0s", self.parts(said))

    def test_a_part_split_by_a_pause_counts_only_the_seconds_of_that_hold(self):
        self.runs("1", "2")

        def turn(run):
            self.slow(f"walk {run.key}", 11 if run.key == "1" else 20, lambda: self.command() if run.key == "1" else None)
            return run

        self.patch(mock.patch.object(self.engine, "end_if_merged", turn))
        said = self.timed()
        self.assertEqual(self.parts(said)[0], "advance_all 20.0s")
        self.assertIn("Held the lock for 31.0s", said[0])
        self.assertNotIn("retry_writes", said[0])

    def test_the_wait_for_checks_in_a_merge_splits_its_part(self):
        self.merges("a")

        def finish(engine, cfg, url, pending):
            self.at += 4
            with launch.unlocked():
                self.at += 100
            self.at += 30

        self.patch(mock.patch.object(merging, "_finish_or_end", finish))
        said = self.timed()
        self.assertEqual(self.parts(said)[0], "finish_merges 30.0s")
        self.assertIn("Longest hold: 30.0s", said[0])

    def test_a_hold_of_50_seconds_logs_its_parts_once(self):
        self.phase("check_approvals", seconds=40, asks=False)
        self.phase("restack_all", seconds=10, asks=False)
        self.timed()
        [(repo, key, seconds, parts)] = self.held_events()
        self.assertEqual((repo, key, seconds, parts[:2]), ("workshop", "lock", 50.0, [("check_approvals", 40.0), ("restack_all", 10.0)]))

    def test_a_shorter_hold_logs_no_event(self):
        self.phase("check_approvals", seconds=49.9, asks=False)
        self.timed()
        self.assertEqual(self.held_events(), [])

    def test_one_that_ends_in_a_pause_counts_as_one_with_no_lock(self):
        self.phase("check_approvals", act=lambda: setattr(self, "code", "new"))
        said = self.timed()
        self.assertEqual(len(said), 1)
        self.assertRegex(said[0], r"Longest hold: 11\.0s \(check_approvals 11\.0s, [^)]*\)\. Pauses: 1$")
        self.assertNotIn("finish_merges", said[0])
        self.assertEqual(self.store.read(TICK_HEALTH), {})
        for name, ran in (self.outside | self.after).items():
            self.assertEqual(ran.call_count, 1, name)

    def test_looks_it_did_not_apply_stay_for_the_next_tick(self):
        self.phase("resume_answers", act=lambda: setattr(self, "code", "new"))
        self.timed()
        self.assertEqual((self.saved_looks(), self.settled, self.counted()), (["one", "two"], [], [2]))

    def test_looks_it_applied_are_not_applied_again(self):
        self.phase("check_approvals", act=lambda: setattr(self, "code", "new"))
        self.timed()
        self.assertEqual((self.saved_looks(), len(self.settled), self.counted()), ([], 2, [0]))


class EventLog(Ticks):
    def waits(self):
        return [(e["command"], e["seconds"]) for e in self.store.history() if e["type"] == "lock_waited"]

    def test_a_command_that_did_not_wait_is_logged(self):
        launch.waited(self.state, lambda: None, "retry repo/1")
        self.assertEqual(self.waits(), [("retry repo/1", 0.0)])

    def test_a_command_that_waited_is_logged_with_its_seconds(self):
        self.hold_for(7)
        launch.waited(self.state, lambda: self.done.append("ran"), "retry repo/1")
        self.assertEqual((self.done, self.waits()), (["ran"], [("retry repo/1", 7.0)]))

    def test_one_that_gave_up_is_logged_too(self):
        self.hold_for(launch.PATIENCE * 2)
        with self.assertRaises(launch.ToolError), contextlib.redirect_stderr(io.StringIO()):
            launch.waited(self.state, lambda: None, "retry repo/1")
        self.assertEqual(self.waits(), [("retry repo/1", float(launch.PATIENCE))])

    def test_the_tick_and_a_take_with_no_name_are_not(self):
        launch.locked(self.state, lambda: None, launch.TICK_WAIT, "tick")
        launch.waited(self.state, lambda: None)
        self.assertEqual(self.waits(), [])

    def hold_for(self, seconds):
        busy = launch.Turn(self.state)
        self.assertTrue(busy.take())
        self.addCleanup(busy.release)

        def sleep(_):
            self.at += 1
            if self.at >= seconds:
                busy.release()

        self.patch(mock.patch.object(launch.time, "sleep", sleep))

    def test_an_event_that_cannot_be_written_stops_no_command(self):
        (self.state / "events.jsonl").mkdir()
        with contextlib.redirect_stderr(io.StringIO()) as err:
            launch.waited(self.state, lambda: self.done.append("ran"), "retry repo/1")
        self.assertEqual(self.done, ["ran"])
        self.assertEqual(len(err.getvalue().splitlines()), 1, err.getvalue())


class OtherWalks(Ticks):
    """`advance` and `refresh` walk the runs with the tick's functions, and keep the lock."""

    def setUp(self):
        super().setUp()
        self.state = Path(os.environ["XDG_STATE_HOME"]) / "workshop"
        patcher = mock.patch.dict(os.environ, {"XDG_STATE_HOME": str(self.root / "xdg")})
        self.patch(patcher)
        self.state = self.root / "xdg" / "workshop"
        self.store = Engine(self.tools, type(self.store)(self.state), lambda run: self.source, self.throttle).store
        self.runs("1", "2", pr="https://x.test/o/r/pull/1")

    def dispatch(self, command):
        def walk(engine, run):
            self.slow(f"walk {run.key}", then=lambda: self.command() if run.key == "1" else None)
            return run

        with mock.patch.object(Engine, "end_if_merged", walk), mock.patch.object(Engine, "land", lambda engine, run: walk(engine, run)):
            self.assertEqual(cli.dispatch([command]), 0)
        self.assertEqual(self.done, ["walk 1", "walk 2"])

    def test_advance_keeps_the_lock(self):
        with mock.patch.object(Engine, "land"):
            self.dispatch("advance")

    def test_refresh_keeps_the_lock(self):
        self.patch(cli_patch("show_refresh"))
        self.dispatch("refresh")


class AnyOrder(Ticks):
    """The rules that hold however long each step takes and whenever commands ask."""

    def scenario(self, seed, act):
        """A tick over runs and saved merges, with slow steps of any length and commands at any of them."""
        random_ = self.random = random.Random(seed)
        keys = [str(n) for n in range(random_.randint(1, 4))]
        self.runs(*keys, pr="https://x.test/o/r/pull/1")
        urls = [f"m{n}" for n in range(random_.randint(0, 4))]
        self.merges(*urls, tick=random_.random() < 0.5)

        def step(label):
            self.slow(label, random_.choice((1, 9, 10, 40)), lambda: self.command(act=act) if random_.random() < 0.4 else None)

        def advance(run):
            step(f"walk {run.key}")
            self.store.save(run)
            return run

        def land(run):
            step(f"land {run.key}")
            self.store.save(run)

        self.patch(mock.patch.object(self.engine, "end_if_merged", advance))
        self.patch(mock.patch.object(self.engine, "land", land))
        self.patch(mock.patch.object(merging, "_finish_or_end", lambda engine, cfg, url, pending: step(f"merge {url}")))
        for name in ("resume_answers", "check_approvals", "forget_updates", "restack_all", "start_reviews"):
            self.patch(mock.patch.object(tick, name, lambda *a, name=name: step(name)))

    def seeds(self):
        self.paused = 0
        for seed in SEEDS:
            with self.subTest(seed=seed):
                self.setUp()
                try:
                    yield seed
                finally:
                    self.doCleanups()
        self.assertGreater(self.paused, len(SEEDS) // 2)  # else the rules went untried

    def tick(self):
        turn, through = super().tick()
        self.paused += turn.pauses
        return turn, through

    def test_the_parts_add_up_to_the_longest_hold(self):
        for seed in self.seeds():
            self.scenario(seed, lambda: None)
            self.patch(mock.patch.object(tick, "start_ready"))

            def finish(engine, cfg, url, pending):
                self.at += self.random.uniform(0, 40)
                with launch.unlocked():
                    self.at += self.random.uniform(0, 40)
                self.at += self.random.uniform(0, 40)

            self.patch(mock.patch.object(merging, "_finish_or_end", finish))
            turn, _ = self.tick()
            self.assertAlmostEqual(sum(seconds for _, seconds in turn.parts), turn.longest)
            self.assertEqual(turn.parts, sorted(turn.parts, key=lambda one: -one[1]))

    def test_no_pause_comes_while_the_tick_has_the_landing_lock(self):
        for seed in self.seeds():
            free = []

            def take():
                with (self.state / merging.TICK_MERGE_LOCK).open("a") as lock:
                    try:
                        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                        free.append(True)
                    except BlockingIOError:
                        free.append(False)

            self.scenario(seed, take)
            self.patch(mock.patch.object(tick, "start_ready"))
            self.tick()
            self.assertNotIn(False, free)

    def test_the_tick_undoes_nothing_a_command_saved(self):
        for seed in self.seeds():
            reasons, dropped, gone = {}, set(), set()

            def change():
                what = self.random.choice(("answer", "drop", "gone", "add"))
                runs, merges = self.store.all(), self.store.read(MERGING)
                if what == "answer" and runs:
                    run = self.random.choice(runs)
                    run.reason = reasons[run.key] = f"answer {len(self.done)}"
                    self.store.save(run)
                elif what == "drop" and merges:
                    url = self.random.choice(list(merges))
                    dropped.add(url)
                    merging.drop(self.engine, url)
                elif what == "gone" and runs:
                    run = self.random.choice(runs)
                    gone.add(run.key)
                    self.store.path(run.repo, run.key).unlink()
                else:
                    self.store.write(MERGING, merges | {f"new {len(self.done)}": {"since": 0}})

            self.scenario(seed, change)
            self.patch(mock.patch.object(tick, "start_ready"))
            self.tick()
            now = {run.key: run.reason for run in self.store.all()}
            self.assertEqual({key: now[key] for key in reasons if key not in gone}, {key: why for key, why in reasons.items() if key not in gone})
            self.assertFalse(gone & set(now))
            self.assertFalse(dropped & set(self.store.read(MERGING)))
            self.assertEqual([e for e in self.store.history() if e["type"] == "check_failed"], [])

    def test_a_pause_never_takes_the_runs_past_max_active(self):
        for seed in self.seeds():
            limit = random.Random(seed).randint(1, 3)
            self.write_config(top=f"max_active = {limit}")
            self.cfg = config()
            taken = []

            def take():
                if len(launch.running(self.engine)) < limit:
                    taken.append(f"taken-{len(taken)}")
                    self.runs(taken[-1], stands="working")

            self.scenario(seed, take)
            self.work_items.queue = [f"DE-{n}" for n in range(4)]
            self.patch(mock.patch.object(self.engine, "advance", lambda run: run))

            def begin(engine, cfg, name, key, **_):
                self.runs(key, stands="working")
                self.slow(f"begin {key}", then=lambda: self.command(act=take))
                return self.store.load(name, key)

            self.patch(mock.patch.object(tick, "begin", begin))
            self.tick()
            self.assertLessEqual(len(launch.running(self.engine)), limit)


if __name__ == "__main__":
    unittest.main()
