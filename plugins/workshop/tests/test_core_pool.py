"""The pool of cores that every test run shares: docs/reference/commands.md, "Sharing the cores"."""

import isolation  # noqa: F401
import importlib.util
import io
import json
import os
import random
import shlex
import signal
import subprocess
import sys
import tempfile
import time
import unittest
from contextlib import redirect_stderr
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from workshop import cores, suite  # noqa: E402
from workshop import tools as workshop_tools  # noqa: E402
from workshop.launch import Turn, bad_cores  # noqa: E402
from workshop.store import TOP, Run, Store  # noqa: E402
from test_suite_line import PATIENCE, WORKSHOP, scripted, until  # noqa: E402

CORES = len(os.sched_getaffinity(0))
# A stand-in suite: says which cores it has, then runs until its release file appears.
HOLD = """import json, os, pathlib, sys, time
name = pathlib.Path(sys.argv[1])
(name.parent / f"{name.name}.new").write_text(json.dumps({"cores": sorted(os.sched_getaffinity(0)), "count": os.environ.get("WORKSHOP_CORES"), "auto": os.environ.get("PYTEST_XDIST_AUTO_NUM_WORKERS")}))
with open(name.parent / "order", "a") as order: order.write(name.name + "\\n")
os.replace(name.parent / f"{name.name}.new", name.with_suffix(".has"))
while not name.with_suffix(".go").exists(): time.sleep(0.02)
"""


class Pool(unittest.TestCase):
    """Each test has a HOME of its own, so a pool of its own, never the machine's."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.home, self.state = self.tmp / "home", self.tmp / "state" / "workshop"
        self.config = self.home / ".config" / "workshop" / "config.toml"
        self.config.parent.mkdir(parents=True)
        self.size(1)
        kept = (suite.HELD, cores.HELD, cores.COUNT, "WORKSHOP_CONFIG", "PYTEST_XDIST_AUTO_NUM_WORKERS")
        self.env = {name: value for name, value in os.environ.items() if name not in kept} | {"HOME": str(self.home), "XDG_STATE_HOME": str(self.tmp / "state")}
        self.started: list[subprocess.Popen] = []
        self.names: list[str] = []
        self.addCleanup(self.stop)

    def stop(self):
        for name in self.names:
            self.release(name)
        for process in self.started:
            try:
                process.communicate(timeout=PATIENCE)
            except subprocess.TimeoutExpired:
                process.kill()
                process.communicate()

    def size(self, cores_in_it):
        self.config.write_text(f"test_cores = {cores_in_it}\n", encoding="utf-8")

    def spawn(self, argv, cwd=None, **env):
        process = subprocess.Popen(argv, cwd=cwd or self.tmp, env=self.env | env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        self.started.append(process)
        return process

    def wrap(self, *argv, files=True, cwd=None, **env):
        return self.spawn([WORKSHOP, "suite", *(["--files"] if files else []), "--", *argv], cwd, **env)

    def hold(self, name, *args, **how):
        """A run that keeps its cores until `release(name)`."""
        self.names.append(name)
        return self.wrap(*scripted(self.tmp, HOLD, str(self.tmp / name), *args), **how)

    def release(self, name):
        (self.tmp / f"{name}.go").touch()

    def has(self, name):
        path = self.tmp / f"{name}.has"
        until(path.exists)
        return json.loads(path.read_text(encoding="utf-8"))

    def order(self):
        return (self.tmp / "order").read_text(encoding="utf-8").split()

    def queued(self, process):
        said = process.stderr.readline()
        self.assertIn("Waiting", said)
        return said

    def run_of(self, key, **fields):
        """A run record with a worktree of its own, and that folder."""
        worktree = self.tmp / "wt" / key
        worktree.mkdir(parents=True, exist_ok=True)
        Store(self.state).save(Run("r", key, "/r", "main", {"steps": []}, worktree=str(worktree), **fields))
        return worktree

    def top(self, item):
        self.state.mkdir(parents=True, exist_ok=True)
        (self.state / TOP).write_text(json.dumps({"item": item}), encoding="utf-8")


class Size(Pool):
    def test_the_default_is_three_quarters_of_the_cores_and_at_least_one(self):
        for machine, size in ((1, 1), (2, 1), (3, 2), (16, 12)):
            with self.subTest(machine=machine), mock.patch.object(os, "cpu_count", return_value=machine):
                self.assertEqual(cores.default_size(), size)

    def test_only_a_whole_number_of_the_cores_of_the_machine_is_a_size(self):
        with mock.patch.object(os, "cpu_count", return_value=16):
            for good in ({}, {"test_cores": 1}, {"test_cores": 16}):
                self.assertEqual(bad_cores(good), "")
            for bad in (0, -1, 17, 1.5, "4", True):
                with self.subTest(bad=bad):
                    self.assertIn("test_cores", bad_cores({"test_cores": bad}))

    def test_a_bad_size_stops_the_suite_with_the_name_of_the_key(self):
        self.size(0)
        got = self.wrap(*scripted(self.tmp, "print('ran')"))
        said = got.communicate(timeout=PATIENCE)
        self.assertEqual((got.returncode, said[0]), (2, ""))
        self.assertIn("test_cores must be a whole number", said[1])

    def test_with_no_config_the_suite_takes_the_default_and_says_so(self):
        self.config.unlink()
        got = self.wrap(*scripted(self.tmp, "print('ran')"))
        said = got.communicate(timeout=PATIENCE)
        self.assertEqual((got.returncode, said[0]), (0, "ran\n"))
        self.assertIn(f"test_cores is the default, {cores.default_size()}", said[1])

    def test_a_number_that_is_no_count_of_test_workers_asks_for_nothing(self):
        for script, most in (("pytest -n auto 2>&1 | tail -n 5", 0), ("git log -n 1; make -j2 build; pytest -n 6 a | head -n 1", 6), ("nice -n 10 pytest a", 0), ("ls | xargs -n 1 bats -j 3", 3), ("pytest -k 'x -n 2'", 0)):
            for argv in (["sh", "-c", script], ["sh", "-c", '"$@"', "sh", "sh", "-c", script]):  # the second is how `qa` starts
                with self.subTest(argv=argv):
                    self.assertEqual(cores.asked(argv), most)

    def test_a_command_in_a_list_asks_for_its_workers(self):
        for command, most in (("pytest -n 8 a.py", 8), ("bats --jobs 2 a.bats", 2)):
            with self.subTest(command=command), mock.patch.object(suite, "run") as run:
                suite.hold(["", "", "sh", "-c", workshop_tools.script(["true", command])])
                self.assertEqual(cores.asked(run.call_args.args[0]), most)

    def test_every_generated_list_asks_for_the_most_workers_its_test_commands_name(self):
        before = ("", "X=1 ", "cd a && ", "uv run ", "uvx --with pytest-xdist==3.9.0 ", "timeout 9 ", "true; ", "echo 'it''s' | ", "if true\nthen ", "cat <<'END@'\npytest -n 99\nEND@\n")
        after = ("", " a.py", " 'a b.py' \"it's.py\"", " -k 'x -n 99'", " \\\n  a.py", " 2>&1 | tail -n 99", " # pytest -n 99", " && git log -n 99", "; make -j 99")
        runners = {"pytest": ("-n {}", "-n{}", "-n={}", "--numprocesses {}", "--numprocesses={}"), "pytest@9.2.0": ("-n {}",), "bats": ("-j {}", "-j{}", "--jobs {}", "--jobs={}")}
        none = ("true", "git log -n 99", "make -j 99 build", "echo 'pytest -n 99'", "# bats -j 99", "pytest a.py", "pytest -n auto", "tail -n 99 a | sort", "cat <<END@\nbats -j 99\nEND@")
        for seed in range(500):
            pick = random.Random(seed)
            command, most = [], 0
            for at in range(pick.randrange(1, 7)):
                end = f"END{at}"  # its own, as two heredocs of a list with one end word can hide a command between them
                if pick.random() < 0.4:
                    command.append(pick.choice(none).replace("END@", end))
                    continue
                count, runner = pick.randrange(1, 33), pick.choice(list(runners))
                start = pick.choice(before).replace("END@", end)
                text = f"{start}{runner} {pick.choice(runners[runner]).format(count)}{pick.choice(after)}" + ("\nfi" if start.startswith("if") else "")
                command.append(f"sh -c {shlex.quote(text)}" if pick.random() < 0.2 else text)
                most = max(most, count)
            with self.subTest(seed=seed, command=command), mock.patch.object(suite, "run") as run:
                for one in command:
                    subprocess.run(["sh", "-nc", one], check=True)  # a whole command, as the shell reads it
                suite.hold(["", "", "sh", "-c", workshop_tools.script(command)])
                self.assertEqual(cores.asked(run.call_args.args[0]), most)

    def test_the_most_workers_a_command_names_is_what_it_asks_for(self):
        for argv, most in ((["pytest", "-n", "4", "tests"], 4), (["pytest", "-n16"], 16), (["pytest", "--numprocesses=3"], 3), (["bats", "--jobs", "8"], 8), (["bats", "-j2"], 2), (["sh", "-c", "pytest -n 2 a && bats -j 6 b"], 6), (["pytest", "-n", "auto"], 0), (["pytest", "tests/test_n.py"], 0)):
            with self.subTest(argv=argv):
                self.assertEqual(cores.asked(argv), most)


@unittest.skipIf(CORES < 4, "needs four cores")
class Sharing(Pool):
    def test_a_run_keeps_to_the_cores_it_was_given(self):
        self.size(2)
        self.hold("a")
        got = self.has("a")
        self.assertEqual((len(got["cores"]), got["count"], got["auto"]), (2, "2", "2"))

    def test_more_processes_than_cores_all_stay_on_the_cores_of_the_run(self):
        self.size(2)
        code = "import os, subprocess, sys\nprint(sorted(os.sched_getaffinity(0)), flush=True)\nfor _ in range(6): subprocess.run([sys.executable, '-c', 'import os; print(sorted(os.sched_getaffinity(0)))'], check=True)\n"
        seen = self.wrap(*scripted(self.tmp, code)).communicate(timeout=PATIENCE)[0].splitlines()
        self.assertEqual((len(seen), len(set(seen)), len(json.loads(seen[0]))), (7, 1, 2))

    def test_two_busy_suites_one_of_them_top_never_add_up_to_more_than_the_pool(self):
        self.size(4)
        other, top = self.run_of("2"), self.run_of("1")
        self.top("r/1")
        self.hold("a", files=False, cwd=other)
        first = self.has("a")["cores"]
        self.hold("b", cwd=top)
        second = self.has("b")["cores"]  # at once, beside the other one
        self.assertEqual((len(first), len(second)), (2, 2))
        self.assertFalse(set(first) & set(second))

    def test_the_top_item_goes_first_and_the_rest_in_the_order_they_came(self):
        for files in (True, False):
            with self.subTest(files=files):
                (self.tmp / "order").unlink(missing_ok=True)
                names = [f"{name}{files:d}" for name in ("held", "second", "third", "top")]
                folders = [self.run_of(str(key)) for key in (2, 3, 4, 1)]
                self.top("r/9")
                self.hold(names[0], files=files, cwd=folders[0])
                self.has(names[0])
                for name, folder in zip(names[1:], folders[1:]):
                    self.queued(self.hold(name, files=files, cwd=folder))
                self.top("r/1")  # set while they wait
                for name in (names[0], names[3], names[1], names[2]):
                    self.has(name)
                    self.release(name)
                until(lambda: len(self.order()) == 4)
                self.assertEqual(self.order(), [names[0], names[3], names[1], names[2]])

    def test_a_half_written_top_item_counts_for_none(self):
        folders = [self.run_of(str(key)) for key in (2, 3, 1)]
        self.hold("a", cwd=folders[0])
        self.has("a")
        self.queued(self.hold("b", cwd=folders[1]))
        self.queued(self.hold("c", cwd=folders[2]))
        for broken in ("", '{"item": "r/', "[]"):
            (self.state / TOP).write_text(broken, encoding="utf-8")
            time.sleep(0.5)
        self.release("a")
        self.has("b")
        self.release("b")
        self.has("c")
        self.assertEqual(self.order(), ["a", "b", "c"])

    def test_the_second_check_of_the_top_item_is_the_top_item(self):
        self.size(4)
        other, check = self.run_of("2"), self.run_of("check-1", check_of="1", independent=True)
        self.run_of("1")
        self.top("r/1")
        self.hold("a", cwd=other)
        self.assertEqual(len(self.has("a")["cores"]), 2)  # half, as the top item has a live run
        self.hold("b", cwd=check)
        self.assertEqual(len(self.has("b")["cores"]), 2)  # the rest, which only a run of the top item gets

    def test_a_lower_size_leaves_running_tests_alone(self):
        self.size(2)
        first = self.hold("a")
        self.assertEqual(len(self.has("a")["cores"]), 2)
        self.size(1)
        self.queued(self.hold("b"))
        self.assertIsNone(first.poll())
        self.release("a")
        self.assertEqual(len(self.has("b")["cores"]), 1)

    def test_runs_that_start_at_once_never_share_a_core(self):
        self.size(3)
        code = """import os, pathlib, sys, time
log = pathlib.Path(sys.argv[1])
given = sorted(os.sched_getaffinity(0))
with log.open("a") as out: out.write(f"+ {' '.join(map(str, given))}\\n")
time.sleep(0.3)
with log.open("a") as out: out.write(f"- {' '.join(map(str, given))}\\n")
"""
        runs = [self.wrap(*scripted(self.tmp, code, str(self.tmp / "log"))) for _ in range(12)]
        self.assertEqual([run.wait(PATIENCE) for run in runs], [0] * 12)
        busy: list[str] = []
        for line in (self.tmp / "log").read_text(encoding="utf-8").splitlines():
            sign, *given = line.split()
            if sign == "-":
                busy = [core for core in busy if core not in given]
                continue
            self.assertFalse(set(busy) & set(given))
            busy += given
            self.assertLessEqual(len(busy), 3)

    def test_a_run_inside_another_uses_the_cores_of_the_outer_one(self):
        self.size(2)
        inner = scripted(self.tmp, "import os; print(sorted(os.sched_getaffinity(0)), os.environ['WORKSHOP_CORES'])")
        for flag in ("--files", ""):
            with self.subTest(flag=flag):
                outer = f"import os, subprocess\nprint(sorted(os.sched_getaffinity(0)), 2, flush=True)\nsubprocess.run([{WORKSHOP!r}, 'suite', *{[flag] if flag else []}, '--', *{inner}], check=True)\n"
                got = self.wrap(*scripted(self.tmp, outer))
                lines = got.communicate(timeout=PATIENCE)[0].splitlines()
                self.assertEqual((got.returncode, len(lines), lines[0]), (0, 2, lines[1]))

    def test_a_full_suite_inside_a_run_with_cores_and_one_waiting_in_line_both_end(self):
        self.size(1)
        inner = scripted(self.tmp, "print('inner')")
        outer = f"import pathlib, subprocess, sys, time\nbase = pathlib.Path({str(self.tmp)!r})\n(base / 'outer.has').write_text('{{}}')\nwhile not (base / 'outer.go').exists(): time.sleep(0.02)\nsys.exit(subprocess.run([{WORKSHOP!r}, 'suite', '--', *{inner}]).returncode)\n"
        self.names.append("outer")
        holding = self.wrap(*scripted(self.tmp, outer))
        self.has("outer")
        waiting = self.hold("full", files=False)  # first in line for a full suite, with every core taken
        self.queued(waiting)
        self.release("outer")
        self.assertEqual(holding.communicate(timeout=PATIENCE)[0], "inner\n")
        self.has("full")

    def test_one_full_suite_runs_at_a_time_with_cores_to_spare(self):
        self.size(4)
        self.hold("a", files=False)
        self.has("a")
        self.assertIn("Waiting in line", self.queued(self.hold("b", files=False)))
        self.release("a")
        self.has("b")

    def test_a_full_suite_waits_for_four_cores_and_nothing_overtakes_it(self):
        self.size(4)
        self.hold("a", "-n", "1")
        self.has("a")
        self.assertIn("No core is free", self.queued(self.hold("full", files=False)))
        self.queued(self.hold("b", "-n", "1"))
        self.release("a")
        self.assertEqual(len(self.has("full")["cores"]), 4)
        self.assertFalse((self.tmp / "b.has").exists())

    def test_a_named_run_starts_with_what_is_free(self):
        self.size(3)
        self.hold("a", "-n", "2")
        self.assertEqual(len(self.has("a")["cores"]), 2)
        self.hold("b")
        self.assertEqual(len(self.has("b")["cores"]), 1)


class Freed(Pool):
    def next_runs(self):
        self.assertEqual(self.wrap(*scripted(self.tmp, "pass")).wait(PATIENCE), 0)

    def test_cores_are_free_after_a_failure(self):
        self.assertEqual(self.wrap(*scripted(self.tmp, "import sys; sys.exit(3)")).wait(PATIENCE), 3)
        self.next_runs()

    def test_cores_are_free_after_a_kill(self):
        for number in (signal.SIGTERM, signal.SIGKILL):
            with self.subTest(number.name):
                (self.tmp / "a.has").unlink(missing_ok=True)
                run = self.hold("a")
                self.has("a")
                run.send_signal(number)
                run.wait(PATIENCE)
                self.next_runs()

    def test_cores_are_free_after_a_stop_at_the_time_limit(self):
        run = self.hold("a", files=False, **{suite.LIMIT: "1"})
        self.assertNotEqual(run.wait(PATIENCE), 0)
        self.next_runs()

    def test_a_run_killed_in_the_queue_lets_the_next_one_start(self):
        self.hold("a")
        self.has("a")
        first = self.hold("b")
        self.queued(first)
        self.queued(self.hold("c"))
        first.kill()
        first.wait(PATIENCE)
        self.release("a")
        self.has("c")
        self.assertEqual(self.order(), ["a", "c"])

    def test_a_pool_that_cannot_be_made_ends_the_run_and_names_the_path(self):
        blocked = self.home / ".local" / "state" / "workshop-suite"
        blocked.mkdir(parents=True)
        (blocked / cores.POOL).write_text("in the way", encoding="utf-8")
        got = self.wrap(*scripted(self.tmp, "print('ran')"))
        out, said = got.communicate(timeout=PATIENCE)
        self.assertEqual((got.returncode, out), (1, ""))
        self.assertIn(str(blocked / cores.POOL), said)

    def test_a_wait_for_cores_is_said_and_noted(self):
        self.hold("a")
        self.has("a")
        work = self.tmp / "work"
        work.mkdir()
        began = time.time()
        waiting = self.wrap(*scripted(self.tmp, "pass"), cwd=work)
        self.queued(waiting)
        time.sleep(1)
        self.release("a")
        self.assertRegex(waiting.communicate(timeout=PATIENCE)[1], r"Test runs waited for cores for \d+ seconds\.")
        with mock.patch.dict(os.environ, {"HOME": str(self.home)}):
            for seconds in (workshop_tools.Tools().in_line(work, began, time.time()), workshop_tools.Tools().waited_for_cores(work, began, time.time())):
                self.assertGreater(seconds, 0.5)

    def test_a_wait_of_one_look_is_said_too(self):
        looks = iter([False, True])

        def take(want):
            want.short = True
            return next(looks)

        with mock.patch.dict(os.environ, self.env, clear=True), mock.patch.object(cores.Want, "take", take), redirect_stderr(io.StringIO()) as said:
            began = time.time()
            suite._ready(["pytest"], str(self.tmp / "qa.line"), "pytest", False)
            noted = workshop_tools.Tools().waited_for_cores(Path.cwd(), began, time.time())
        self.assertIn("Test runs waited for cores for 1 seconds.", said.getvalue())
        self.assertEqual(cores.waited(noted), cores.waited_in([self.tmp / "qa.cores"]))
        self.assertEqual(cores.waited(0), "")

    def test_a_qa_that_waits_for_cores_does_not_start_its_clock_or_its_time_limit(self):
        self.hold("a")
        self.has("a")
        report, finished, started = self.tmp / "qa.md", self.tmp / "qa.exit", self.tmp / "qa.line"
        started.write_text("", encoding="utf-8")
        with mock.patch.dict(os.environ, self.env, clear=True):
            workshop_tools.Tools().start_command("echo ran", self.tmp, report, finished, then="true", limit=1, line=started, full=False)
        until(lambda: (self.tmp / "qa.cores").exists())
        time.sleep(2.5)  # past the limit, which hasn't started
        self.assertEqual((started.read_text(encoding="utf-8"), finished.exists()), ("", False))
        self.release("a")
        until(lambda: finished.exists() and finished.read_text(encoding="utf-8"))
        self.assertEqual(finished.read_text(encoding="utf-8").strip(), "0")
        self.assertIn("waited for cores", report.read_text(encoding="utf-8"))
        self.assertGreater(float((self.tmp / "qa.cores").read_text(encoding="utf-8")), 2)


class Workers(Pool):
    @unittest.skipIf(CORES < 2 or not importlib.util.find_spec("xdist"), "needs two cores and pytest-xdist")
    def test_pytest_gets_no_more_workers_than_cores(self):
        self.size(2)
        tests = self.tmp / "suite"
        tests.mkdir()
        (tests / "test_workers.py").write_text("import os, pathlib, pytest\n@pytest.mark.parametrize('n', range(40))\ndef test_one(n):\n    (pathlib.Path(__file__).parent / f\"worker-{os.environ.get('PYTEST_XDIST_WORKER')}\").touch()\n", encoding="utf-8")
        for asked in ("16", "auto"):
            with self.subTest(asked=asked):
                for old in tests.glob("worker-*"):
                    old.unlink()
                got = self.wrap(sys.executable, "-m", "pytest", "-n", asked, "-p", "no:cacheprovider", "test_workers.py", cwd=tests)
                out = got.communicate(timeout=PATIENCE)
                self.assertEqual(got.returncode, 0, out)
                self.assertEqual(sorted(path.name for path in tests.glob("worker-*")), ["worker-gw0", "worker-gw1"])

    def test_bats_gets_no_more_jobs_than_cores(self):
        self.size(1)
        tools = self.tmp / "tools"
        tools.mkdir()
        (tools / "bats").write_text('#!/bin/sh\necho "$@"\n', encoding="utf-8")
        (tools / "bats").chmod(0o755)
        for given, got in (("--jobs 16 a.bats", "--jobs 1 a.bats"), ("-j16 a.bats", "-j1 a.bats"), ("-j 4", "-j 1"), ("--jobs=9 -t", "--jobs=1 -t"), ("a.bats", "a.bats")):
            with self.subTest(given):
                run = self.wrap("bats", *shlex.split(given), PATH=f"{tools}:{self.env['PATH']}")
                self.assertEqual(run.communicate(timeout=PATIENCE)[0], f"{got}\n")


class Rules(unittest.TestCase):
    """The pool's own rules, on runs made up from fixed seeds: no core has two owners, the pool is never passed, the others have half of it beside a top item, and one full suite runs at a time."""

    def test_no_order_of_takes_and_releases_breaks_them(self):
        for seed in range(40):
            with self.subTest(seed=seed):
                self.play(random.Random(seed))

    def play(self, made):
        root = Path(tempfile.mkdtemp())
        store = Store(root / "state")
        for key in ("1", "2", "3"):
            store.save(Run("r", key, "/r", "main", {"steps": []}))
        store.save(Run("r", "check-1", "/r", "main", {"steps": []}, check_of="1", independent=True))
        top = made.choice(["", "r/1", "r/2", "r/gone"])
        (root / "state" / TOP).write_text(json.dumps({"item": top}), encoding="utf-8")
        ours = {top, "r/check-1"} if top == "r/1" else {top} if top == "r/2" else set()
        size, pool = made.randint(1, CORES), root / cores.POOL
        waiting, running = [], []
        for _ in range(60):
            step = made.random()
            if step < 0.4:
                full = made.random() < 0.3
                want = cores.Want(pool, store, made.choice(["r/1", "r/2", "r/3", "r/check-1", ""]), Turn(root, "test") if full else None, full, False, made.choice([0, 1, 2, 16]), size)
                waiting.append(want.__enter__())
            elif step < 0.7 and running:
                for lock in running.pop(made.randrange(len(running))).locks:
                    lock.close()
            elif waiting:
                want = made.choice(waiting)
                if want.take():
                    want.__exit__()
                    waiting.remove(want)
                    running.append(want)
                    half = max(1, size // 2)
                    self.assertGreaterEqual(len(want.given), min(cores.FULL_NEEDS, want.asks or size, half if ours else size) if want.full else 1)
            given = [cpu for want in running for cpu in want.given]
            self.assertEqual(len(given), len(set(given)))
            self.assertLessEqual(len(given), size)
            self.assertLessEqual(sum(want.full for want in running), 1)
            if ours:
                self.assertLessEqual(sum(len(want.given) for want in running if want.run not in ours), max(1, size // 2))
        for want in (*waiting, *running):
            want.__exit__()
            for lock in want.locks:
                lock.close()


class DenyRules(unittest.TestCase):
    def test_the_form_for_named_files_gets_round_no_rule(self):
        self.assertTrue(workshop_tools.refuses_acting("workshop suite --files -- uvx --from x workshop approve 1"))
        for changes_nothing in (False, True):
            rules = [rule[5:-1] for rule in workshop_tools.agent_settings(Path("/w"), base="main", changes_nothing=changes_nothing)["permissions"]["deny"] if rule.startswith("Bash(")]
            through = [one for one in (rule.replace("*", "x") for rule in rules) if suite.accepted(one.split()) and not any(workshop_tools._glob(rule, f"workshop suite --files -- {one}") for rule in rules)]
            self.assertEqual(through, [])

    def test_the_usage_names_the_form_for_named_files(self):
        with redirect_stderr(io.StringIO()) as said:
            self.assertEqual(suite.cli(["--files"]), 2)
        self.assertIn("[--files]", said.getvalue())


if __name__ == "__main__":
    unittest.main()
