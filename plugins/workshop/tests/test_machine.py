"""The tick logs the load of the machine beside the runs: features/machine.md. A made-up /proc stands for the machine."""

import isolation  # noqa: F401
import contextlib
import fcntl
import io
import json
import os
import random
import shutil
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from test_otel import attributes, records, serve
from workshop import boardview, cores, events, share, suite, tick
from workshop.features import machine, otel
from workshop.store import Run, Store

ROOT = Path(__file__).resolve().parents[3]
SHARES = ("cpu", "cpu_wait", "memory_wait", "io_wait", "ram", "swap")
AVERAGES = ("cpu", "cpu_wait", "memory_wait", "io_wait", "seconds")


class Machine(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        self.proc, self.line = self.folder / "proc", self.folder / "line"
        self.store = Store(self.folder / "state")
        self.now, self.awake = 1_000_000.0, 500.0
        self.engine = SimpleNamespace(store=self.store, clock=lambda: self.now)
        patches = (
            mock.patch.object(machine, "PROC", self.proc),
            mock.patch.object(machine, "AWAKE", lambda: self.awake),
            mock.patch.object(suite, "line_root", lambda: self.line),
            mock.patch.dict(os.environ, {"CLAUDE_CONFIG_DIR": folder.name}),
            mock.patch("socket.gethostname", return_value="box"),
        )
        for patch in patches:
            patch.start()
            self.addCleanup(patch.stop)
        self.write()

    def write(self, busy=100, idle=900, available=4_000_000, swap=(2_000_000, 1_500_000), load=1.5, waited=None, boot="one"):
        """The made-up /proc. `waited` is the microseconds of each pressure file."""
        (self.proc / "sys" / "kernel" / "random").mkdir(parents=True, exist_ok=True)
        (self.proc / "pressure").mkdir(exist_ok=True)
        (self.proc / "sys" / "kernel" / "random" / "boot_id").write_text(boot + "\n")
        (self.proc / "stat").write_text(f"cpu  {busy} 0 0 {idle} 0 0 0 0 0 0\ncpu0 1 0 0 1 0 0 0 0 0 0\ncpu1 1 0 0 1 0 0 0 0 0 0\nintr 1\n")
        (self.proc / "meminfo").write_text(f"MemTotal: 16000000 kB\nMemAvailable: {available} kB\nSwapTotal: {swap[0]} kB\nSwapFree: {swap[1]} kB\n")
        (self.proc / "loadavg").write_text(f"9.00 {load} 0.10 1/100 1\n")
        for resource, total in ({"cpu": 0, "memory": 0, "io": 0} if waited is None else waited).items():
            (self.proc / "pressure" / resource).write_text(f"some avg10=0.00 avg60=0.00 avg300=0.00 total={total}\nfull avg10=0.00 avg60=0.00 avg300=0.00 total=999999999\n")

    def later(self, seconds=300):
        self.now += seconds
        self.awake += seconds

    def consult(self, cfg=None):
        machine.consult(self.engine, cfg or {})

    def logged(self):
        return [e for e in self.store.history() if e["type"] == "machine"]

    def last(self):
        self.consult()
        return self.logged()[-1]


class Figures(Machine):
    def test_an_event_has_each_figure_of_the_machine(self):
        found = self.last()
        self.assertEqual({name: found[name] for name in ("repo", "key", "host", "cores", "load", "ram", "swap", "runs", "steps", "agents", "tests_running", "tests_waiting")}, {"repo": "workshop", "key": "machine", "host": "box", "cores": 2, "load": 1.5, "ram": 75.0, "swap": 25.0, "runs": 0, "steps": [], "agents": 0, "tests_running": 0, "tests_waiting": 0})

    def test_a_machine_with_no_swap_has_none_in_use(self):
        self.write(swap=(0, 0))
        self.assertEqual(self.last()["swap"], 0)

    def test_the_first_event_leaves_out_what_needs_an_earlier_reading(self):
        self.assertFalse(set(AVERAGES) & set(self.last()))

    def test_processor_use_is_the_average_over_a_skipped_tick(self):
        self.consult()
        self.later(600)
        self.write(busy=700, idle=1100)
        found = self.last()
        self.assertEqual((found["cpu"], found["seconds"]), (75.0, 600))

    def test_each_wait_is_its_share_of_the_awake_time(self):
        self.consult()
        self.later()
        self.now += 3600  # asleep, which the counters miss
        self.write(busy=200, waited={"cpu": 30_000_000, "memory": 60_000_000, "io": 150_000_000})
        found = self.last()
        self.assertEqual((found["cpu_wait"], found["memory_wait"], found["io_wait"], found["seconds"]), (10.0, 20.0, 50.0, 3900))

    def test_with_no_pressure_files_the_fields_are_left_out(self):
        shutil.rmtree(self.proc / "pressure")
        for busy in (100, 200):
            (self.proc / "stat").write_text(f"cpu  {busy} 0 0 900 0 0 0 0\ncpu0 1\n")
            found = self.last()
            self.later()
        self.assertEqual(found["cpu"], 100.0)
        self.assertFalse({"cpu_wait", "memory_wait", "io_wait"} & set(found))
        self.assertNotIn(None, found.values())

    def test_one_missing_or_unreadable_pressure_file_leaves_out_its_field_alone(self):
        def missing(path):
            path.unlink()

        def unreadable(path):
            path.unlink()
            path.mkdir()

        def odd(path):
            path.write_text("full avg10=0.00 total=1\n")

        for spoil in (missing, unreadable, odd):
            with self.subTest(spoil.__name__):
                shutil.rmtree(self.proc / "pressure")
                self.write()
                self.consult()
                self.later()
                self.write(busy=200)
                spoil(self.proc / "pressure" / "memory")
                found = self.last()
                self.later()
                self.assertEqual({"cpu_wait", "memory_wait", "io_wait"} & set(found), {"cpu_wait", "io_wait"})

    def test_a_damaged_state_leaves_out_the_averages_once(self):
        for saved in ("", '{"at": 1', "[1]", '"x"', '{"at": "x", "idle": null}', json.dumps({"at": 1, "mono": 1, "idle": "1", "total": 2, "boot": "one"}), '{"at": NaN, "total": 1e999}'):
            with self.subTest(saved=saved), redirect_stdout(io.StringIO()), mock.patch("sys.stderr", io.StringIO()):
                self.consult()
                self.later()
                (self.store.root / machine.STATE).write_text(saved)
                before = len(self.logged())
                found = self.last()
                self.assertEqual(len(self.logged()), before + 1)
                self.assertFalse(set(AVERAGES) & set(found))
                self.later()
                self.write(busy=int(self.now))
                self.assertLessEqual(set(AVERAGES), set(self.last()))
                self.write()

    def test_after_a_restart_the_averages_are_left_out_once(self):
        for name, restarted in (("lower counters", {"busy": 1, "idle": 5}), ("a new boot with higher counters", {"busy": 5000, "idle": 9000, "boot": "two"})):
            with self.subTest(name):
                self.write()
                self.consult()
                self.later()
                self.write(**restarted)
                self.assertFalse(set(AVERAGES) & set(self.last()))
                self.later()
                self.write(**restarted | {"busy": restarted["busy"] + 100})
                self.assertEqual(self.last()["cpu"], 100.0)
                self.later()

    def test_no_share_is_ever_below_0_or_above_100(self):
        dice = random.Random(1600)

        def any_count():
            return dice.choice((0, 1, dice.randint(0, 1000), dice.randint(0, 10**12)))

        seen = set()
        for _ in range(300):
            self.later(dice.choice((300, 301, 10**6)))
            self.awake -= dice.choice((0, 299.999))  # a short awake span against a long wait
            self.write(busy=any_count(), idle=any_count(), available=any_count() * 100, swap=(any_count(), any_count()), waited={"cpu": any_count(), "memory": any_count(), "io": any_count()}, boot=dice.choice(("one", "one", "one", "two")))
            self.consult()
            found = self.logged()[-1]
            for name in SHARES:
                if name in found:
                    seen.add(name)
                    self.assertTrue(0 <= found[name] <= 100, (name, found[name]))
        self.assertEqual(seen, set(SHARES))


class Rate(Machine):
    def test_ticks_at_0_299_and_300_seconds_log_at_0_and_300(self):
        counted = []
        for at in (0, 299, 300):
            self.now = 1_000_000.0 + at
            self.consult()
            counted.append(len(self.logged()))
        self.assertEqual(counted, [1, 1, 2])

    def test_a_clock_that_moved_back_logs_one_and_counts_from_there(self):
        self.consult()
        self.now -= 3600
        self.awake += 300
        self.write(busy=200)
        found = self.last()
        self.assertEqual((found["cpu"], len(self.logged()), "seconds" in found), (100.0, 2, False))
        self.later(299)
        self.consult()
        self.later(1)
        self.write(busy=300)
        self.assertEqual((self.last()["seconds"], len(self.logged())), (300, 3))

    def test_two_ticks_at_once_log_one_event(self):
        def meanwhile(proc):
            self.consult()  # a second tick, while the first one reads
            return 0

        with mock.patch("workshop.system.agents_open", meanwhile):
            self.consult()
        self.assertEqual(len(self.logged()), 1)

    def test_a_tick_killed_between_its_two_writes_loses_the_event_and_adds_none(self):
        with mock.patch.object(self.store, "note", side_effect=KeyboardInterrupt), self.assertRaises(KeyboardInterrupt):
            self.consult()
        self.later(299)
        self.consult()
        self.assertEqual(self.logged(), [])
        self.later(1)
        self.consult()
        self.assertEqual(len(self.logged()), 1)

    def test_no_two_events_are_under_five_minutes_apart_whatever_the_ticks_do(self):
        dice = random.Random(300)
        wrote = self.store.note
        for trial in range(40):
            (self.store.root / machine.STATE).unlink(missing_ok=True)
            times = []

            def note(*args, **fields):
                if dice.random() < 0.1:
                    raise KeyboardInterrupt
                times.append(self.now)
                wrote(*args, **fields)

            with mock.patch.object(self.store, "note", note):
                for _ in range(40):
                    self.later(dice.choice((0, 1, 150, 299, 299.999, 300, 301, 900)))
                    with contextlib.suppress(KeyboardInterrupt):
                        self.consult()
            self.assertTrue(times)
            self.assertTrue(all(b - a >= 300 for a, b in zip(times, times[1:])), (trial, times))

    def test_a_live_check_and_a_machine_with_no_proc_log_nothing(self):
        self.consult({"live_check": {"inside": True}})
        with mock.patch.object(machine, "PROC", self.folder / "none"):
            self.consult()
        self.assertEqual(self.logged(), [])
        self.assertFalse((self.store.root / machine.STATE).exists())


class Beside(Machine):
    def test_live_runs_are_those_that_hold_a_slot_with_their_steps(self):
        pipeline = {"steps": [{"id": "build", "kind": "agent"}]}
        for key, more in (("1", {}), ("2", {}), ("3", {"queued_at": 1.0})):
            run = Run("r", key, "/r", "main", pipeline, **more)
            self.store.save(run)
        self.store.path("r", "4").write_text("{")
        found = self.last()
        self.assertEqual((found["runs"], found["steps"]), (3, ["build", "build"]))

    def test_a_test_run_with_cores_and_one_that_waits_are_read_and_left_alone(self):
        pool = self.line / cores.POOL

        def want():
            return cores.Want(pool, self.store, "r/1", None, False, False, 1, 1)

        first, second = want(), want()
        with first:
            self.assertTrue(first.take())
        self.addCleanup(lambda: [lock.close() for lock in (*first.locks, *second.locks)])
        with second:
            self.assertFalse(second.take())
            found = self.last()
            self.assertEqual((found["tests_running"], found["tests_waiting"]), (1, 1))
            self.assertFalse(second.take())
            for lock in first.locks:
                lock.close()
            self.assertTrue(second.take())

    def test_a_pool_that_stays_busy_leaves_out_the_test_runs_and_is_not_waited_for(self):
        pool = self.line / cores.POOL
        pool.mkdir(parents=True)
        with (pool / "lock").open("a") as held:
            fcntl.flock(held, fcntl.LOCK_EX)
            found = self.last()
        self.assertFalse({"tests_running", "tests_waiting"} & set(found))


class Ticking(Machine):
    def timed_tick(self):
        stubs = {name: mock.DEFAULT for name in ("name_check", "read_limits", "warm_work_items", "warm_watched", "check_chat", "poll", "sync_checkouts", "score", "open_health")}
        with mock.patch.multiple(tick, **stubs) as found, mock.patch.object(tick, "locked", return_value=False), mock.patch.object(tick.looks, "save", return_value=set()), mock.patch("workshop.features.having") as having, redirect_stdout(io.StringIO()) as out:
            found["name_check"].return_value = False
            found["warm_watched"].return_value = set()
            found["open_health"].return_value = ({}, {})
            having.side_effect = lambda hook: {"machine": machine} if hook == "consult" else {}
            tick.timed_tick(self.engine, {"repos": {}}, self.store.root)
        return out.getvalue()

    def setUp(self):
        super().setUp()
        self.engine.tools = mock.Mock(reads={}, silent="", asked=False)
        self.engine.throttle = mock.Mock()

    def test_a_tick_that_never_gets_the_lock_still_logs(self):
        self.timed_tick()
        self.assertEqual(len(self.logged()), 1)

    def test_a_fault_costs_the_tick_nothing_else(self):
        (self.proc / "meminfo").write_text("nothing\n")
        said = self.timed_tick()
        self.assertIn("features/machine.py consult failed", said)
        self.assertEqual(self.logged(), [])
        self.assertIn("looks_saved", [e["type"] for e in self.store.history()])  # the tick went on past the lock


class Sent(Machine):
    def send(self, **env):
        server = serve(self)
        env = {"CLAUDE_CODE_ENABLE_TELEMETRY": "1", "OTEL_LOGS_EXPORTER": "otlp", "OTEL_EXPORTER_OTLP_ENDPOINT": f"http://127.0.0.1:{server.server_port}"} | env
        (self.folder / "settings.json").write_text(json.dumps({"env": env}))
        with redirect_stdout(io.StringIO()):
            otel.consult(self.engine, {})  # marks where live events start
            self.consult()
            self.later()
            self.write(busy=200)
            self.consult()
            otel.consult(self.engine, {})
        sent = [(body, one) for _, _, body, _ in server.got for one in records(body)]
        self.assertEqual(len(sent), 2)
        return sent[-1]

    def test_each_field_reaches_the_store_and_the_host_tag_names_the_machine(self):
        _, one = self.send(OTEL_RESOURCE_ATTRIBUTES="host=desk")
        got, logged = attributes(one), self.logged()[-1]
        fields = events.table()["machine"].required | events.table()["machine"].optional
        self.assertEqual(set(logged) - set(events.COMMON), set(fields))  # each field in the table, and no other
        self.assertEqual(one["body"]["stringValue"], "machine")
        for name in fields:
            with self.subTest(name):
                self.assertIn(name, got)
                if name != "steps":
                    self.assertEqual(str(got[name]), str(logged[name]))
        self.assertEqual(got["host"], "desk")

    def test_with_no_host_tag_the_name_of_the_machine_goes_out(self):
        _, one = self.send()
        self.assertEqual(attributes(one)["host"], "box")


class Elsewhere(unittest.TestCase):
    def event(self, kind, at, **fields):
        return {"at": at, "type": kind, "repo": "workshop", "key": "machine", **fields}

    def test_the_days_of_the_shared_file_are_the_same_with_and_without_the_events(self):
        log = [{"at": "2026-12-02T09:00:00Z", "type": "claimed", "repo": "r", "key": "1"}]
        idle = [self.event("machine", f"2026-12-{day:02}T09:00:00Z") for day in (1, 5)]
        both = [share.build(found, "", "2026-12-06", None, None) for found in (log, [idle[0], *log, idle[1]])]
        self.assertEqual([(one["first_day"], one["last_day"]) for one in both], [("2026-12-02", "2026-12-02")] * 2)

    def test_the_recent_events_of_the_board_leave_it_out(self):
        log = [{"at": "2026-12-02T09:00:00Z", "type": "claimed", "repo": "r", "key": "1"}, *[self.event("machine", "2026-12-02T10:00:00Z")] * 3]
        self.assertEqual(boardview.recent(log, 2), boardview.recent(log[:1], 2))
        self.assertEqual(len(boardview.recent(log, 2)), 1)

    def test_the_reference_page_lists_the_event_with_each_field(self):
        page = (ROOT / "docs" / "reference" / "events.md").read_text(encoding="utf-8")
        event = events.table()["machine"]
        for name in ("machine", *event.required, *event.optional):
            with self.subTest(name):
                self.assertIn(f"`{name}`", page)
        self.assertIn("`workshop events`", page)


if __name__ == "__main__":
    unittest.main()
