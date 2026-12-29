"""One `advance` waits for the lock at a time, and none that exits early leaves an event with no walk after it."""

import isolation  # noqa: F401
import contextlib
import fcntl
import io
import os
import random
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))

from cli_patch import cli_patch  # noqa: E402
from test_lock_queue import WAITER  # noqa: E402
from workshop import __main__ as cli  # noqa: E402
from workshop import launch, line  # noqa: E402
from workshop.store import Run, Store  # noqa: E402

PLUGIN = Path(__file__).resolve().parents[1]
PATIENCE = 60  # seconds, far past any wait that passes
# A walk that says which code it is and what it read, then goes on until `busy` is gone.
WALK = """
def advance_all(engine):
    root = state_root()
    with open(root / "order", "a") as order: order.write("CODE " + (root / "run").read_text() + "\\n")
    while (root / "busy").exists(): time.sleep(0.02)

if __name__ == "__main__":
"""


def until(check):
    deadline = time.monotonic() + PATIENCE
    while not check():
        if time.monotonic() > deadline:
            raise AssertionError("waited too long")
        time.sleep(0.02)


class Home(unittest.TestCase):
    plugin = PLUGIN

    def setUp(self):
        self.home = Path(tempfile.mkdtemp())
        self.root = self.home / "state" / "workshop"
        self.config = self.home / ".config" / "workshop" / "config.toml"
        self.env = os.environ | {"HOME": str(self.home), "XDG_CONFIG_HOME": str(self.home / ".config"), "XDG_STATE_HOME": str(self.home / "state")}
        self.config.parent.mkdir(parents=True)
        self.config.write_text(f'[repos.r]\npath = "{self.home}"\n', encoding="utf-8")

    def spawn(self, *argv):
        process = subprocess.Popen(argv, env=self.env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        self.addCleanup(process.communicate)
        self.addCleanup(process.kill)
        return process

    def workshop(self, *argv):
        return self.spawn(str(self.plugin / "bin" / "workshop"), *argv)

    def hold(self):
        self.root.mkdir(parents=True, exist_ok=True)
        lock = (self.root / "lock").open("w")
        self.addCleanup(lock.close)
        fcntl.flock(lock, fcntl.LOCK_EX)
        return lock

    def queue(self):
        """The pids in line, first to last."""
        return [int(entry.name.partition("-")[2]) for entry in sorted((self.root / "queue").glob("[0-9]*"))]

    def queued(self, process):
        until(lambda: process.pid in self.queue() or process.poll() is not None)
        self.assertIsNone(process.poll(), "it ended with no wait")
        return process

    def ends(self, process, code=0):
        said = process.communicate(timeout=PATIENCE)
        self.assertEqual(process.returncode, code, said)
        return said


class Line(Home):
    def test_twenty_put_one_ahead_of_the_retry_that_joins_after_them(self):
        self.hold()
        Store(self.root).save(Run("r", "1", str(self.home), "main", {"name": "p", "steps": []}))
        advances = [self.workshop("advance") for _ in range(20)]
        until(lambda: all(one.poll() is not None or one.pid in self.queue() for one in advances))
        retry = self.queued(self.workshop("retry", "r/1"))
        ahead = self.queue()[: self.queue().index(retry.pid)]
        self.assertEqual(len(ahead), 1)
        self.assertEqual([one.returncode for one in advances if one.pid not in ahead], [0] * 19)

    def test_a_second_one_exits_within_a_second_and_adds_no_file(self):
        self.hold()
        first = self.queued(self.workshop("advance"))
        before, took = os.listdir(self.root / "queue"), []
        for _ in range(3):  # the best of three, as other work on the machine slows one
            asked = time.monotonic()
            self.ends(self.workshop("advance"))
            took.append(time.monotonic() - asked)
            self.assertEqual(os.listdir(self.root / "queue"), before)
        self.assertLess(min(took), 1)
        self.assertIsNone(first.poll())
        self.assertIn("Usage: workshop advance", self.ends(self.workshop("advance", "--help"))[0])

    def test_a_killed_one_stops_nobody(self):
        lock = self.hold()
        self.queued(self.workshop("advance")).kill()
        after = self.queued(self.workshop("advance"))
        lock.close()
        self.ends(after)
        self.assertEqual(self.queue(), [])

    def test_it_makes_the_folders_that_are_missing(self):
        for missing in (self.root, self.root / "queue"):
            with self.subTest(missing=missing.name):
                shutil.rmtree(missing, ignore_errors=True)
                self.ends(self.workshop("advance"))
                self.assertTrue((self.root / "queue").is_dir())

    def test_a_config_that_cannot_be_read_fails_and_none_at_all_does_not(self):
        self.config.write_text("[", encoding="utf-8")
        self.ends(self.workshop("advance"), 1)
        self.config.unlink()
        self.ends(self.workshop("advance"))
        self.assertFalse(self.root.exists())


class Walks(Home):
    """A copy of workshop in a repo of its own, so its code can change while an `advance` waits."""

    def setUp(self):
        super().setUp()
        self.plugin = self.home / "clone" / "plugins" / "workshop"
        shutil.copytree(PLUGIN, self.plugin, ignore=shutil.ignore_patterns("tests", "evals", "__pycache__"))
        self.main = self.plugin / "workshop" / "__main__.py"
        self.code = self.main.read_text(encoding="utf-8")
        self.git("init", "-q")
        self.ship("old")
        self.root.mkdir(parents=True)
        (self.root / "run").write_text("1")

    def git(self, *argv):
        subprocess.run(["git", "-C", str(self.home / "clone"), "-c", "user.name=t", "-c", "user.email=t@example.com", *argv], check=True, capture_output=True)

    def ship(self, name):
        self.main.write_text(self.code.replace('\nif __name__ == "__main__":\n', WALK.replace("CODE", name)), encoding="utf-8")
        self.git("add", "-A")
        self.git("commit", "-qm", name)

    def later(self):
        return self.queued(self.spawn(sys.executable, "-c", WAITER, str(PLUGIN), str(self.root), "later"))

    def order(self):
        order = self.root / "order"
        return order.read_text().splitlines() if order.exists() else []

    def test_one_that_arrives_once_another_has_begun_sees_what_changed_since(self):
        (self.root / "busy").touch()
        first = self.workshop("advance")
        until(lambda: self.order() == ["old 1"])
        (self.root / "run").write_text("2")
        second = self.queued(self.workshop("advance"))
        (self.root / "busy").unlink()
        self.ends(first)
        self.ends(second)
        self.assertEqual(self.order(), ["old 1", "old 2"])

    def test_it_keeps_its_place_ahead_of_a_later_command(self):
        lock = self.hold()
        first, later = self.queued(self.workshop("advance")), self.later()
        lock.close()
        self.ends(first)
        self.ends(later)
        self.assertEqual(self.order(), ["old 1", "later"])

    def test_on_changed_code_it_walks_with_the_new_code_from_the_end_of_the_line(self):
        lock = self.hold()
        first, later = self.queued(self.workshop("advance")), self.later()
        self.ship("new")
        lock.close()
        self.ends(first)
        self.ends(later)
        self.assertEqual(self.order(), ["later", "new 1"])

    def test_one_that_arrives_during_the_restart_leaves_a_walk(self):
        lock = self.hold()
        first = self.queued(self.workshop("advance"))
        self.ship("new")
        lock.close()
        until(lambda: first.pid not in self.queue())
        self.ends(self.workshop("advance"))
        self.ends(first)
        self.assertIn(self.order(), (["new 1"], ["new 1"] * 2))

    def test_a_restart_that_cannot_start_is_an_error(self):
        lock = self.hold()
        first = self.queued(self.workshop("advance"))
        self.ship("new")
        (self.plugin / "bin" / "workshop").unlink()
        lock.close()
        self.assertIn("can't start again", self.ends(first, 1)[1])
        self.assertEqual(self.order(), [])


class Clock(Home):
    """Time moves only as something sleeps, so a long wait takes no time."""

    def setUp(self):
        super().setUp()
        self.at, self.frees = 0.0, []
        clock = SimpleNamespace(monotonic=lambda: self.at, sleep=self.sleep, time=time.time, time_ns=time.time_ns)
        for patch in (mock.patch.dict(os.environ, self.env), mock.patch.object(launch, "time", clock)):
            patch.start()
            self.addCleanup(patch.stop)

    def sleep(self, seconds):
        self.at += seconds
        if self.frees and self.at >= self.frees[0][0]:
            self.frees.pop(0)[1].close()

    def held_for(self, seconds):
        self.frees.append((self.at + seconds, self.hold()))

    def test_it_waits_past_three_minutes(self):
        self.held_for(1000)
        with cli_patch("advance_all") as walked:
            self.assertEqual(cli.dispatch(["advance"]), 0)
        walked.assert_called_once()
        self.assertGreaterEqual(self.at, 1000)

    def test_the_log_of_the_tick_gives_the_wait_apart_from_the_time_held(self):
        def tick(*asked):
            self.at += 7
            with launch.unlocked():
                self.at += 50  # a pause that waits for no lock
                self.held_for(20)
            self.at += 3

        self.held_for(40)
        engine = mock.MagicMock()
        engine.tools.reads, engine.store.root = {}, self.root
        with cli_patch("name_check", return_value=False), cli_patch("warm_watched", return_value={}), cli_patch("consult_operator"), cli_patch("check_chat"), cli_patch("poll"), \
                mock.patch("workshop.tick.score"), mock.patch("workshop.tick.open_health", return_value=(0, 0)), cli_patch("tick", side_effect=tick), mock.patch("workshop.workstream_lead.collect"), \
                contextlib.redirect_stdout(io.StringIO()) as out:
            cli.timed_tick(engine, {"repos": {}}, self.root)
        held = [line for line in out.getvalue().splitlines() if line.startswith("Held the lock for")]
        self.assertEqual(len(held), 1)
        self.assertRegex(held[0], r"^Held the lock for 10\.0s, after a wait of 60\.\ds for it\. Longest hold: 7\.0s \(setup 7\.0s\)\. Pauses: 1$")


class AnyOrder(unittest.TestCase):
    hold = Home.hold

    def log(self, *words):
        with open(self.root / "log", "a", encoding="utf-8") as log:
            log.write(" ".join(map(str, words)) + "\n")

    def arrive(self, name, work):
        if pid := os.fork():
            return pid
        try:
            self.log("arrive", name)
            cli.advance_once(self.root, lambda: (self.log("begin", name), self.nap(work)))
        finally:
            os._exit(0)

    def test_each_early_exit_leaves_a_walk_that_begins_after_it(self):
        rng, self.nap = random.Random(1433), time.sleep
        with mock.patch.object(launch, "code_commit", return_value=launch.STARTED), mock.patch.object(launch.time, "sleep", lambda _: self.nap(0.002)):
            for turn in range(40):
                self.root, pids, killed = Path(tempfile.mkdtemp()), [], set()
                lock = self.hold()
                try:
                    first = self.arrive("first", 0)
                    until(lambda: line.waiting(self.root))
                    early = self.arrive("early", 0)
                    until(lambda: os.waitpid(early, os.WNOHANG)[0])
                finally:
                    fcntl.flock(lock, fcntl.LOCK_UN)  # closing it is not enough, as each fork shares it
                for name in range(12):
                    pids.append(self.arrive(name, rng.choice((0, 0.005, 0.02))))
                    self.nap(rng.choice((0, 0, 0.002, 0.01)))
                    if turn % 2 and rng.random() < 0.2:
                        os.kill(target := rng.choice(pids), signal.SIGKILL)  # not reaped yet, so the pid is still its own
                        killed.add(pids.index(target))
                pids.append(self.arrive("last", 0))
                for pid in [first, *pids]:
                    os.waitpid(pid, 0)
                lines = (self.root / "log").read_text(encoding="utf-8").splitlines()
                begun = [at for at, said in enumerate(lines) if said.startswith("begin")]
                self.assertNotIn("begin early", lines)
                for name in ["early", *([] if killed else [*range(12), "last"])]:
                    if f"begin {name}" not in lines:
                        self.assertGreater(max(begun), lines.index(f"arrive {name}"), (turn, name, lines))
                os.waitpid(self.arrive("after", 0), 0)
                self.assertIn("begin after", (self.root / "log").read_text(encoding="utf-8"), "what a killed one left stopped the next")


if __name__ == "__main__":
    unittest.main()
