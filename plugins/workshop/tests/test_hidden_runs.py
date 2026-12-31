"""The one command that runs every hidden test of a proof, on one claim of cores: docs/reference/commands.md, "Sharing the cores"."""

import isolation  # noqa: F401
import contextlib
import json
import os
import random
import signal
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from workshop import hidden, hidden_runs  # noqa: E402
from workshop.tools import Tools  # noqa: E402
from test_suite_line import until  # noqa: E402
import test_core_pool  # noqa: E402  as modules, so their tests aren't collected here again
import test_engine_proof_hidden  # noqa: E402


def gone(pid):
    try:
        return Path(f"/proc/{pid}/stat").read_text(encoding="utf-8").rpartition(")")[2].split()[0] == "Z"
    except (FileNotFoundError, ProcessLookupError):
        return True


class Real(test_core_pool.Pool):
    """The engine starts the real command, in a pool of its own. Each hidden test's `TEST` is the shell it runs."""

    def start(self, *scripts, command='eval "$TEST"', limit=0):
        case = test_engine_proof_hidden.Hidden("to_proof")
        case.setUp()
        self.case, self.engine, tools = case, case.engine, case.tools
        env = mock.patch.dict(os.environ, self.env, clear=True)
        env.start()
        self.addCleanup(env.stop)
        subprocess.run(["git", "init", "-q", str(tools.work)], check=True)
        real = Tools()
        tools.proof_snapshot, tools.touched, tools.running, tools.stop_command = real.proof_snapshot, real.touched, real.running, real.stop_command
        tools.start_command = lambda *args, **more: real.start_command(*args[:4], "true", **more)
        if limit:
            self.engine._proof_limit = lambda run, step: limit
        entries = [{"line": line, "files": ["tests/test_lock.py"], "test": script} for line, script in enumerate(scripts, 1)]
        entries += [{"line": line, "reason": "No test."} for line in range(len(scripts) + 1, 4)]
        run = case.to_proof(commands={"test": command}, entries=entries)
        self.pid, self.started_at = run.command_pid, run.command_started
        self.addCleanup(lambda: real.stop_command(self.pid, 1, started=self.started_at))
        return run

    def finished(self):
        path = self.case.records() / "proof-hidden.exit"
        until(lambda: path.exists() and path.read_text(encoding="utf-8"))
        return path.read_text(encoding="utf-8").strip()

    def codes(self):
        return {path.name: path.read_text(encoding="utf-8").strip() for path in sorted(self.case.records().glob("proof-hidden-*.exit"))}

    def output(self, at):
        return hidden.command_file(self.case.kept(), f"proof-hidden-{at}", "log").read_text(encoding="utf-8")

    def test_three_hidden_tests_take_one_claim_and_the_same_cores(self):
        self.size(2)
        said = f'echo "$WORKSHOP_CORES_HELD $WORKSHOP_CORES $(grep Cpus_allowed_list /proc/self/status)" >> {self.tmp}/claims'
        # The workers the command names are read as before, so it asks for one core of the two.
        run = self.start(said, said, said, command='true || pytest -n 1; eval "$TEST"')
        self.assertEqual(self.finished(), "0")  # no tick ran between them
        claims = (self.tmp / "claims").read_text(encoding="utf-8").splitlines()
        self.assertEqual((len(claims), len(set(claims))), (3, 1), claims)
        self.assertEqual(claims[0].split()[1], "1", claims)
        self.assertEqual(self.engine.advance(run).current["id"], "ai-review")

    def test_a_run_in_the_queue_gets_no_core_until_the_last_hidden_test_ends(self):
        order = self.tmp / "order"
        self.start(f"echo t0 >> {order}; while [ ! -e {self.tmp}/on ]; do sleep 0.02; done", f"sleep 0.3; echo t1 >> {order}", f"sleep 0.3; echo t2 >> {order}")
        until(order.exists)
        waiting = self.hold("second")
        self.queued(waiting)
        (self.tmp / "on").touch()
        self.has("second")
        self.assertEqual(self.order(), ["t0", "t1", "t2", "second"])

    def test_each_has_its_own_log_and_exit_code_and_a_signal_reads_as_a_shell_says_it(self):
        run = self.start("echo one", 'echo two; kill -9 "$$"', "echo three >&2; exit 2")
        self.assertEqual(self.finished(), "0")
        self.assertEqual(self.codes(), {"proof-hidden-0.exit": "0", "proof-hidden-1.exit": "137", "proof-hidden-2.exit": "2"})
        self.assertEqual([self.output(at) for at in range(3)], ["one\n", "two\n", "three\n"])
        self.assertEqual(list(self.case.kept().glob("proof-*.log")), [])  # where the builder could read them
        self.engine.advance(run)
        self.assertIn("its hidden test fails, with exit code 137.", self.case.file("proof.md"))

    def test_each_has_the_limit_to_itself_and_the_wait_for_cores_counts_for_none(self):
        holder = self.hold("first")
        self.has("first")
        run = self.start("sleep 1", f"sleep 60 & echo $! > {self.tmp}/child; wait", f"sleep 1; kill -0 $(cat {self.tmp}/child) 2>/dev/null && echo still there; true", limit=3)
        until(hidden.command_file(self.case.kept(), "proof-hidden", "cores").exists)
        with self.assertRaises(subprocess.TimeoutExpired):
            holder.wait(4)  # the wait is longer than the limit of a test
        self.release("first")
        self.assertEqual(self.finished(), "0")
        self.assertEqual(self.codes(), {"proof-hidden-0.exit": "0", "proof-hidden-1.exit": "timeout", "proof-hidden-2.exit": "0"})
        self.assertEqual(self.output(2), "")
        self.engine.advance(run)
        said = self.case.file("proof.md")
        self.assertIn("Done line 2, 'It stays locked.': its hidden test ran past its time limit.", said)
        self.assertRegex(said, r"Hidden tests: Test runs waited for cores for \d+ seconds\.")

    def test_a_test_that_changes_files_stops_the_run_before_the_next_one_starts(self):
        run = self.start("true", "echo x > made", f"touch {self.tmp}/third")
        self.assertEqual(self.finished(), str(hidden_runs.CHANGED_FILES))
        self.assertFalse((self.tmp / "third").exists())
        run = self.engine.advance(run)
        self.assertEqual((run.stands, run.reason_word), ("stop", "proof-changed-files"))
        self.assertIn("The proof's hidden-1 run changed files", run.reason)
        self.assertIn("made", run.reason)
        self.hold("after")
        self.has("after")

    def test_a_restart_ends_the_test_that_runs_and_starts_no_other(self):
        run = self.start(f"sleep 60 & echo $! > {self.tmp}/child; wait", f"touch {self.tmp}/second")
        child = self.tmp / "child"
        until(lambda: child.exists() and child.read_text(encoding="utf-8").strip())
        self.case.engine.start("repo", "DE-1", self.case.root, "main", run.pipeline, self.case.source, commands=run.commands, restart=True)
        until(lambda: gone(int(child.read_text(encoding="utf-8"))))
        self.hold("after")
        self.has("after")
        self.assertFalse((self.tmp / "second").exists())
        self.assertFalse(self.case.copy().exists())


class Order(unittest.TestCase):
    def test_no_two_overlap_and_none_starts_after_a_change_to_the_files(self):
        """A rule that always holds, over orders built from a fixed seed."""
        pick = random.Random(1792)
        codes = {"pass": "0", "fail": "3", "hang": "timeout", "change": "0"}
        for turn in range(16):
            kinds = [pick.choice(["pass", "pass", "fail", "hang", "change"]) for _ in range(pick.randint(1, 4))]
            with self.subTest(turn=turn, kinds=kinds), tempfile.TemporaryDirectory() as folder:
                folder = Path(folder)
                does = {"pass": "true", "fail": "exit 3", "hang": "sleep 30 & echo $! >> pids; wait", "change": "touch changed"}
                seen = "for p in $(cat pids 2>/dev/null); do kill -0 $p 2>/dev/null && touch overlap; done; echo $$ >> pids"
                tests = [{"test": f"{seen}; {does[kind]}", "log": str(folder / f"{at}.log"), "exit": str(folder / f"{at}.exit")} for at, kind in enumerate(kinds)]
                (folder / "spec.json").write_text(json.dumps({"tree": "tree", "limit": 2, "line": str(folder / "line"), "tests": tests}), encoding="utf-8")

                class Files:
                    def proof_snapshot(self, work):
                        return "other" if (work / "changed").exists() else "tree"

                was = signal.getsignal(signal.SIGTERM)
                try:
                    with contextlib.chdir(folder), mock.patch.object(hidden_runs, "Tools", Files):
                        code = hidden_runs.main([str(folder / "spec.json"), "sh", "-c", 'eval "$TEST"'])
                finally:
                    signal.signal(signal.SIGTERM, was)
                ran = kinds[: kinds.index("change") + 1] if "change" in kinds else kinds
                found = [(folder / f"{at}.exit").read_text(encoding="utf-8").strip() for at in range(len(kinds)) if (folder / f"{at}.exit").exists()]
                self.assertEqual(found, [codes[kind] for kind in ran])
                self.assertEqual(code, hidden_runs.CHANGED_FILES if len(ran) < len(kinds) else 0)
                self.assertFalse((folder / "overlap").exists())


if __name__ == "__main__":
    unittest.main()
