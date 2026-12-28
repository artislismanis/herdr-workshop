import isolation  # noqa: F401
import os
import random
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import test_doctor_landing as landing
from workshop import doctor as module, shell

# Each holds up one thing in a doctor of its own, then sends it a Ctrl-C.
A_WORKER_GETS_IT = """import os, threading, time
def source_check(name, *rest):
    if name == "b":
        while not os.path.exists(sys.argv[1].split()[-1]):
            time.sleep(0.02)
        time.sleep(0.5)  # until the main thread waits for the repos
        signal.pthread_kill(threading.get_ident(), signal.SIGINT)
    return module.Result(name, True)
module.source_check = source_check
"""
IT_COMES_DURING_SUBMIT = """import os, threading, time
def source_check(name, *rest):
    if name == "b":
        time.sleep(4)  # past the end of the halt
    return module.Result(name, True)
module.source_check = source_check
start = threading.Thread.start
def held(thread):
    start(thread)
    if thread.name.endswith("_1"):  # the worker of repo b, which the pool hasn't noted yet
        time.sleep(1)
        os.kill(os.getpid(), signal.SIGINT)
        time.sleep(30)
threading.Thread.start = held
"""
IT_COMES_WHILE_THE_JOBS_ARE_LOCKED = """import os, threading, time
from concurrent.futures import _base
enter = _base._AcquireFutures.__enter__
def held(self):
    enter(self)
    while not os.path.exists(sys.argv[1].split()[-1]):
        time.sleep(0.02)
    signal.raise_signal(signal.SIGINT)
_base._AcquireFutures.__enter__ = held
def source_check(name, *rest):
    if name == "b":
        while not os.path.exists(sys.argv[1].split()[-1]):
            time.sleep(0.02)
        time.sleep(0.5)
        os.kill(os.getpid(), signal.SIGINT)  # for a doctor that never locks the jobs
    return module.Result(name, True)
module.source_check = source_check
"""


class HeldUp(unittest.TestCase):
    def ended(self, held: str) -> list[str]:
        """The preflights that started in a doctor that got a Ctrl-C. Each preflight takes 30 seconds."""
        marks = Path(tempfile.mkdtemp()) / "preflights"
        code = landing.STUBBED.replace("show_doctor({", held + "show_doctor({")
        env = os.environ | {"PYTHONPATH": str(landing.PLUGIN)}
        done = subprocess.run([sys.executable, "-c", code, f"echo $$ >> {marks}; sleep 30; : {marks}", landing.checkout(), landing.checkout()], capture_output=True, text=True, env=env, timeout=20)
        self.assertIn("KeyboardInterrupt", done.stderr)
        groups = marks.read_text().split() if marks.exists() else []
        self.assertEqual(landing.running(set(groups)), [])
        return groups

    def test_a_ctrl_c_that_a_worker_gets_ends_doctor_at_once(self):
        self.ended(A_WORKER_GETS_IT)

    def test_a_ctrl_c_while_a_worker_starts_leaves_it_nothing_to_start(self):
        self.assertEqual(len(self.ended(IT_COMES_DURING_SUBMIT)), 1)

    def test_a_ctrl_c_while_the_jobs_are_locked_still_ends_doctor(self):
        self.ended(IT_COMES_WHILE_THE_JOBS_ARE_LOCKED)


class NothingMoreStarts(unittest.TestCase):
    def setUp(self):
        self.addCleanup(shell.HALT.clear)
        self.started: list[str] = []
        self.stop_at = 0
        self.fake("unresolved", lambda hosts: [])
        self.fake("_tools", lambda: [])
        self.fake("_try", lambda name, *argv: module.Result(name, True))
        self.fake("up_to_date", lambda **how: module.Result("workshop version", True))
        self.fake("github_repo", lambda path: "o/r")
        self.fake("folder_gone", lambda source: "")
        self.fake("make_source", self.counted("source", lambda *args: mock.Mock(ready=lambda: [])))
        real, call = subprocess.run, self.counted("call", lambda argv: subprocess.CompletedProcess(argv, 1, "", "no"))
        patch = mock.patch.object(module.subprocess, "run", lambda argv, **how: call(argv) if "env" in how else real(argv, **how))  # only _call names env
        patch.start()
        self.addCleanup(patch.stop)
        self.fake("run_json", self.counted("gh", lambda *argv, **how: [] if "label" in argv else {"login": "me"}))
        self.fake("script", self.counted("preflight", lambda command: "true"))
        for name in ("repo_trusted", "pipelines", "old_pipelines", "left_out", "prompts", "workflow", "standards_in_use", "worktree_files", "repo_settings"):
            self.fake(name, self.counted(name, getattr(module, name)))

    def fake(self, name, new):
        patch = mock.patch.object(module, name, new)
        patch.start()
        self.addCleanup(patch.stop)

    def counted(self, what, real):
        def start(*args, **how):
            self.started.append(what)
            if len(self.started) == self.stop_at:
                shell.halt()
            return real(*args, **how)

        return start

    def test_after_a_ctrl_c_no_check_starts_wherever_it_lands(self):
        seeded = random.Random(1585)
        repo = {"path": landing.checkout()}
        token = Path(tempfile.mkdtemp()) / "token"
        token.write_text("t", encoding="utf-8")
        for case in range(40):
            drawn = dict(repo)
            if count := seeded.randrange(5):
                drawn["sources"] = [{"provider": "github", "prefix": f"s{n}"} for n in range(count)]
            if seeded.random() < 0.5:
                drawn["commands"] = {"preflight": "true"}
            if seeded.random() < 0.5:
                drawn["auto_approve"] = True
            tokens = {name: f"{name}-secret" for name in ("token", "read", "lead") if seeded.random() < 0.5}
            cfg = {"github": {key: str(token) for key in ("agent_token_file", "read_only_token_file", "lead_token_file")}, "repos": {"r": drawn}}
            self.started, self.stop_at = [], 0
            module.doctor(cfg, launch=False, **tokens)
            self.started, self.stop_at = [], seeded.randint(1, len(self.started))
            with self.subTest(case=case, repo=drawn, tokens=list(tokens), stop_at=self.stop_at):
                with self.assertRaises(module._Halted):
                    module.doctor(cfg, launch=False, **tokens)
                self.assertEqual(len(self.started), self.stop_at, self.started[self.stop_at - 1 :])



if __name__ == "__main__":
    unittest.main()
