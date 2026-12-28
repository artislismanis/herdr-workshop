"""The time limit of each call to another program, and the log's line on a slow one: features/call_limits.md."""

import isolation  # noqa: F401
import contextlib
import io
import os
import random
import signal
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from workshop import __main__, shell, tools
from workshop.features import call_limits
from workshop.shell import ToolError
from workshop.store import Store
from workshop.tools import Tools

PLUGIN = Path(__file__).resolve().parents[1]
SHORT = 0.5  # seconds, in place of the 10 minutes


def alive(pid):
    try:
        return Path(f"/proc/{pid}/stat").read_text().rpartition(")")[2].split()[0] != "Z"
    except OSError:
        return False


def until(found, seconds=30):
    """What `found` gives, once it gives something. It waits on the processes of the test, so it has a deadline of its own."""
    end = time.monotonic() + seconds
    while not (got := found()):
        if time.monotonic() > end:
            raise AssertionError("waited too long")
        time.sleep(0.01)
    return got


class Case(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.addCleanup(self.kill_left)
        self.enterContext(mock.patch.object(shell, "SLOW", None))
        self.enterContext(mock.patch.object(shell, "METER", None))

    def kill_left(self):
        for file in self.root.glob("*.pid"):
            with contextlib.suppress(ProcessLookupError, ValueError):
                os.kill(int(file.read_text()), signal.SIGKILL)

    def script(self, name, body):
        path = self.root / name
        path.write_text(f"#!/bin/sh\n{body}\n")
        path.chmod(0o755)
        return str(path)

    def hanging(self):
        """A command that starts a child and waits for it, and writes both numbers down."""
        return f"sleep 60 & echo $! > {self.root}/child.pid; echo $$ > {self.root}/command.pid; wait"

    def pid(self, name):
        file = self.root / f"{name}.pid"
        return int(until(lambda: file.exists() and file.read_text().strip()))

    def short(self, seconds=SHORT):
        return mock.patch.object(shell, "LIMIT", seconds)


class Limits(Case):
    def test_the_default_is_10_minutes_and_a_long_call_gets_30(self):
        self.assertEqual((shell.LIMIT, shell.LONG_LIMIT), (600, 1800))

    def test_a_call_that_hit_its_limit_starts_once_though_it_looks_like_a_lost_connection(self):
        self.script("gh", f"echo start >> {self.root}/starts; echo 'error connecting to api.github.com' >&2; exec sleep 60")
        with self.short(), mock.patch.dict(os.environ, {"PATH": f"{self.root}{os.pathsep}{os.environ['PATH']}"}), contextlib.redirect_stderr(io.StringIO()), self.assertRaises(ToolError) as failed:
            shell.run("gh", "pr", "comment")
        self.assertIs(type(failed.exception), ToolError)
        self.assertEqual((self.root / "starts").read_text().splitlines(), ["start"])

    def test_a_call_with_no_limit_runs_past_the_default(self):
        slow = self.script("slow", f"sleep {SHORT * 2}; echo done")
        real = subprocess.run
        home = self.root / "home"
        (home / ".local/bin").mkdir(parents=True)
        (home / ".local/bin/workshop").symlink_to(slow)
        (self.root / "xdg-open").symlink_to(slow)
        with self.short(), mock.patch.dict(os.environ, {"PATH": f"{self.root}{os.pathsep}{os.environ['PATH']}"}), mock.patch.object(tools.Path, "home", return_value=home), mock.patch.object(shell.subprocess, "run", side_effect=real) as ran:
            self.assertEqual(Tools().open_link("https://example.test"), "done")
            self.assertEqual(Tools().workshop("refresh").strip(), "done")
        self.assertEqual(ran.call_count, 2)

    def test_a_command_starts_again_only_where_gh_never_reached_github_or_was_refused(self):
        words = ("", "boom", "error connecting to api.github.com", "no such host", "API rate limit exceeded", "HTTP 502", "connection reset by peer", "i/o timeout", "gh: nope (HTTP 304)")
        chance = random.Random(1535)
        for case in range(500):
            name = chance.choice(("gh", "gh", "git", "wt", "sh"))
            ends = [None if chance.random() < 0.2 else (chance.choice((0, 1, 1)), chance.choice(words)) for _ in range(shell.GH_TRIES + 1)]  # None is a hit limit
            starts = []

            def fake(argv, *rest):
                end = ends[len(starts)]
                starts.append(end)
                if end is None:
                    raise subprocess.TimeoutExpired(argv, 1)
                return subprocess.CompletedProcess(argv, end[0], "", end[1])

            with self.subTest(case=case, name=name, ends=ends), mock.patch.object(shell, "_run_bounded", fake), mock.patch.object(shell.time, "sleep"), contextlib.redirect_stderr(io.StringIO()):
                with contextlib.suppress(ToolError):
                    shell.run(name, "x")
                for end in starts[:-1]:
                    self.assertIsNotNone(end)
                    self.assertEqual((name, end[0] != 0, bool(shell.OFFLINE.search(end[1]) or shell.RATE_LIMIT.search(end[1]))), ("gh", True, True))

    def test_each_long_call_names_30_minutes(self):
        limits = {}

        def fake(argv, cwd, stdin, env, timeout, plain_io=False):
            limits[" ".join(argv[:2]) if argv[0] != "sh" else f"sh {argv[2]}"] = timeout
            return subprocess.CompletedProcess(argv, 0, '{"path": "/w"}', "")

        with mock.patch.object(shell, "_run_bounded", fake):
            found = Tools()
            found._wt_switch(self.root, "b")
            found.remove_worktree(self.root, self.root)
            found.push(self.root, "b")
            limits["plain"] = limits.pop("git push")
            found.force_push(self.root, "b", "abc")
            limits["lease"] = limits.pop("git push")
            found.start_ci("start", self.root, "b")
            found.ci_status("status", self.root, "b")
        self.assertEqual(limits, dict.fromkeys(("wt switch", "wt remove", "plain", "lease", "sh start", "sh status"), 30 * 60))

    def test_ci_status_gives_both_outputs_of_a_command_that_fails(self):
        self.assertEqual(Tools().ci_status("echo out; echo err >&2; exit 3", self.root, "b"), "out\nerr")


class Unchanged(Case):
    """A call that ends in time, beside how it ran before it had a limit."""

    def setUp(self):
        super().setUp()
        (self.root / "input").write_text("the input of workshop\n")
        mine, kept = os.open(self.root / "input", os.O_RDONLY), os.dup(0)
        os.dup2(mine, 0)
        os.close(mine)
        self.addCleanup(os.close, kept)
        self.addCleanup(os.dup2, kept, 0)

    @staticmethod
    def outcome(act):
        """What one way of running a command gives, from the start of the input it inherits."""
        os.lseek(0, 0, os.SEEK_SET)
        try:
            done = act()
        except (ToolError, UnicodeDecodeError, OSError) as failed:
            return type(failed).__name__, getattr(failed, "out", ""), str(failed) if isinstance(failed, ToolError) else ""
        return "ok", done, ""

    def old_run(self, argv, stdin, env):
        """The code of `run` before it had a default limit, less the hourly limit, which none of these cases meets."""
        for tried in range(1, shell.GH_TRIES + 1):
            done = subprocess.run(argv, cwd=self.root, input=stdin, capture_output=True, text=True, env=env)
            if not (done.returncode != 0 and argv[0] == "gh" and shell.OFFLINE.search(done.stderr)) or tried == shell.GH_TRIES:
                break
        if done.returncode == 0:
            return done.stdout
        said = f"{argv[0]} {argv[1]} failed: {done.stderr.strip()}"
        offline = argv[0] == "gh" and shell.OFFLINE.search(done.stderr)
        unchanged = argv[0] == "gh" and shell.UNCHANGED.search(done.stderr)
        failed = (shell.Offline if offline else shell.Unchanged if unchanged else ToolError)(said)
        failed.out = done.stdout
        raise failed

    def test_old_and_new_agree_on_generated_commands(self):
        self.script("gh", 'cat "$1"; cat; cat "$2" >&2; exit "$3"')
        env = os.environ | {"PATH": f"{self.root}{os.pathsep}{os.environ['PATH']}"}
        pieces = (b"a", b" ", b"\n", b"\r\n", b"\r", b"\0", "é€".encode(), b"\xff", b"error connecting to", b"gh: nope (HTTP 304)", b'{"a": 1}')
        chance = random.Random(1535)
        with mock.patch.object(shell.time, "sleep"):
            for case in range(150):
                for name in ("out", "err"):
                    (self.root / name).write_bytes(b"".join(chance.choices(pieces, k=chance.randrange(6))))
                argv = ("gh", "out", "err", str(chance.choice((0, 0, 1, 2))))
                stdin = chance.choice((None, "", "in\n", "é\r\nlast"))
                with self.subTest(case=case, argv=argv, stdin=stdin, out=(self.root / "out").read_bytes(), err=(self.root / "err").read_bytes()):
                    old = self.outcome(lambda: self.old_run(argv, stdin, env))
                    for named in ({}, {"timeout": shell.LONG_LIMIT, "plain_io": True}):
                        self.assertEqual(self.outcome(lambda: shell.run(*argv, cwd=self.root, stdin=stdin, env=env, **named)), old)

    def test_run_json_reads_as_before(self):
        self.assertEqual(shell.run_json("echo", '{"a": [1]}'), {"a": [1]})

    def test_a_program_left_running_after_a_call_that_ends_in_time_is_not_killed(self):
        found = shell.run("sh", "-c", f"sleep 60 & echo $! > {self.root}/left.pid; echo out")
        self.assertEqual(found, "out\n")
        self.assertTrue(alive(self.pid("left")))


class SlowCalls(Case):
    def setUp(self):
        super().setUp()
        self.store = Store(self.root / "state")
        call_limits.start(self.store)

    def logged(self):
        return [{name: e[name] for name in ("command", "limit", "hit")} for e in self.store.history() if e["type"] == "slow_call"]

    def test_a_slow_call_and_one_that_hit_its_limit_are_logged_and_a_quick_one_is_not(self):
        shell.run("true", timeout=30)
        self.assertEqual(self.logged(), [])
        shell.run("sleep", "0.3", timeout=0.5)
        with self.assertRaises(ToolError):
            shell.run("sleep", "60", timeout=0.2)
        self.assertEqual(self.logged(), [{"command": "sleep 0.3", "limit": 0.5, "hit": False}, {"command": "sleep 60", "limit": 0.2, "hit": True}])
        self.assertGreaterEqual(self.store.history()[0]["seconds"], 0.3)

    def test_the_line_holds_two_words_at_most(self):
        with self.assertRaises(ToolError):
            shell.run("sh", "-c", "sleep 60 # s3cret-comment", timeout=0.2)
        self.assertEqual(self.logged()[0]["command"], "sh -c")
        self.assertNotIn("s3cret", (self.store.root / "events.jsonl").read_text())

    def test_a_line_that_cant_be_saved_leaves_the_call_its_own_result_and_error(self):
        (self.store.root / "events.jsonl").mkdir()
        said = io.StringIO()
        with contextlib.redirect_stderr(said):
            self.assertEqual(shell.run("sh", "-c", "sleep 0.3; echo out", timeout=0.5), "out\n")
            with self.assertRaisesRegex(ToolError, "^sh -c ran past 0.2 seconds$"):
                shell.run("sh", "-c", "sleep 60", timeout=0.2)
        self.assertEqual(said.getvalue().count("the line on a slow call to sh -c isn't logged: IsADirectoryError"), 2)

    def test_a_workshop_command_logs_to_the_event_log_of_its_state_folder(self):
        (self.root / "config.toml").write_text("[repos]\n")
        env = {"WORKSHOP_CONFIG": str(self.root / "config.toml"), "XDG_STATE_HOME": str(self.root / "saved")}
        with mock.patch.object(shell, "SLOW", None), mock.patch.dict(os.environ, env), contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(__main__.main(["answers"]), 0)
            shell.run("sleep", "0.3", timeout=0.5)
        self.assertEqual([e["command"] for e in Store(self.root / "saved" / "workshop").history() if e["type"] == "slow_call"], ["sleep 0.3"])

    def test_with_no_event_log_the_line_goes_to_stderr(self):
        said = io.StringIO()
        with mock.patch.object(shell, "SLOW", None), contextlib.redirect_stderr(said):
            shell.run("sleep", "0.3", timeout=0.5)
        self.assertRegex(said.getvalue(), r"a slow call: sleep 0\.3 took [\d.]+ of its 0\.5 seconds\n")


class Killed(Case):
    """A tick that is ended from outside, with real processes."""

    def ticking(self, body):
        """A process that does `body` as a tick does, under the handler of the tick."""
        script = f"import subprocess, sys\nsys.path.insert(0, {str(PLUGIN)!r})\nfrom pathlib import Path\nfrom workshop import shell, tick\nfrom workshop.launch import locked\n{body}"
        process = subprocess.Popen([sys.executable, "-c", script], cwd=self.root)
        self.addCleanup(process.wait)
        self.addCleanup(process.kill)
        return process

    def test_sigterm_ends_the_tick_and_the_call_it_waits_on_but_not_the_command_of_a_step(self):
        step = f"subprocess.Popen(['sh', '-c', 'echo $$ > {self.root}/step.pid; exec sleep 60'], start_new_session=True)"
        # The first thing a tick does stands in for the whole of it.
        tick = self.ticking(f"{step}\ntick.name_check = lambda engine, cfg: shell.run('sh', '-c', {self.hanging()!r})\ntick.timed_tick(None, {{}}, Path('.'))")
        waited = [self.pid(name) for name in ("command", "child")]
        step = self.pid("step")
        tick.terminate()
        self.assertEqual(tick.wait(timeout=30), -signal.SIGTERM)
        until(lambda: not any(map(alive, waited)))
        self.assertTrue(alive(step))

    def test_the_next_tick_gets_the_lock_after_one_was_killed_while_a_child_of_it_runs(self):
        hold = f"locked(Path({str(self.root)!r}), lambda: shell.run('sh', '-c', {self.hanging()!r}), what='tick')"
        tick = self.ticking(hold)
        child = self.pid("child")
        tick.kill()
        tick.wait(timeout=30)
        self.assertTrue(alive(child))
        took = self.ticking(f"sys.exit(not locked(Path({str(self.root)!r}), lambda: None, what='tick'))")
        self.assertEqual(took.wait(timeout=30), 0)


if __name__ == "__main__":
    unittest.main()
