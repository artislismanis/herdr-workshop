import isolation  # noqa: F401
import contextlib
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

import test_doctor_landing as landing
from workshop import doctor as module, shell

# Each repo's source check runs its own shell script through _call, after some calls that end at once.
CALLS = """from pathlib import Path
def source_check(name, *rest):
    folder = Path(sys.argv[1])
    for _ in range(int((folder / "quick").read_text())):
        module._call(["true"])
    module._call(["sh", "-c", (folder / name).read_text()])
    return module.Result(name, True)
module.source_check = source_check
"""


class Interrupts(unittest.TestCase):
    def interrupted(self, scripts: list[str], quick: int = 0, delay: float = 0) -> tuple[float, set[str]]:
        """The seconds a doctor took to end after a Ctrl-C sent to it alone, and the process group of each call. A script writes its group to $1 first."""
        folder = Path(tempfile.mkdtemp())
        marks, names = folder / "groups", "abcd"[: len(scripts)]
        (folder / "quick").write_text(str(quick))
        for name, script in zip(names, scripts):
            (folder / name).write_text(f"echo $$ >> {marks}\n{script}")
        code = landing.STUBBED.replace("show_doctor({", CALLS + "show_doctor({").replace('{"preflight": sys.argv[1]}', "{}").replace('zip("ab",', f'zip("{names}",')
        env = os.environ | {"PYTHONPATH": str(landing.PLUGIN)}
        process = subprocess.Popen([sys.executable, "-c", code, str(folder), *(landing.checkout() for _ in names)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, env=env)
        self.addCleanup(process.wait)
        self.addCleanup(process.kill)
        self.addCleanup(self.end, marks)
        deadline = time.monotonic() + 20
        while not (marks.exists() and marks.read_text().endswith("\n")):
            self.assertLess(time.monotonic(), deadline, "no call started")
            time.sleep(0.02)
        time.sleep(delay)
        sent = time.monotonic()
        process.send_signal(signal.SIGINT)
        process.wait(timeout=10)
        return time.monotonic() - sent, set(marks.read_text().split())

    def end(self, marks: Path) -> None:
        for group in marks.read_text().split() if marks.exists() else []:
            with contextlib.suppress(ProcessLookupError):
                os.killpg(int(group), signal.SIGKILL)

    def left(self, groups: set[str]) -> list[str]:
        """What still runs, after the moment a killed process takes to go."""
        deadline = time.monotonic() + 2
        while (found := landing.running(groups)) and time.monotonic() < deadline:
            time.sleep(0.02)
        return found


class EndsAtOnce(Interrupts):
    def test_a_waiting_call_and_the_child_that_holds_its_output_open(self):
        took, groups = self.interrupted(["sleep 30 & wait"])
        self.assertLess(took, 1)
        self.assertEqual(self.left(groups), [])

    def test_a_running_preflight(self):
        marks = Path(tempfile.mkdtemp()) / "groups"
        process = landing.started(f"echo $$ >> {marks}; sleep 30")
        self.addCleanup(process.wait)
        self.addCleanup(process.stdout.close)
        self.addCleanup(process.kill)
        self.addCleanup(self.end, marks)
        deadline = time.monotonic() + 20
        while not (marks.exists() and len(marks.read_text().split()) == 2):
            self.assertLess(time.monotonic(), deadline, "the preflights never started")
            time.sleep(0.02)
        sent = time.monotonic()
        process.send_signal(signal.SIGINT)
        process.wait(timeout=10)
        self.assertLess(time.monotonic() - sent, 1)
        self.assertEqual(self.left(set(marks.read_text().split())), [])


class NothingStillRuns(Interrupts):
    def test_once_a_ctrl_c_ends_doctor_nothing_a_call_started_still_runs(self):
        seeded = random.Random(1591)

        def child(depth: int) -> str:
            ignores = seeded.choice(["", "trap '' INT TERM HUP; "])
            holds = seeded.choice(["", " >/dev/null 2>&1"])
            inner = f"{child(depth - 1)} wait" if depth else "exec sleep 30"
            return f"( {ignores}{inner} ){holds} &"

        for case in range(12):
            scripts = [" ".join([child(seeded.randrange(3)) for _ in range(seeded.randrange(3))] + [seeded.choice(["wait; sleep 30", "exec sleep 30"])]) for _ in range(seeded.randint(1, 4))]
            quick, delay = seeded.randrange(4), seeded.choice([0, 0.01, 0.05, 0.2])
            with self.subTest(case=case, scripts=scripts, quick=quick, delay=delay):
                _, groups = self.interrupted(scripts, quick, delay)
                self.assertEqual(self.left(groups), [])


class OneCall(unittest.TestCase):
    def setUp(self):
        shell.HALT.clear()  # an earlier test in this process can have left it set

    def test_the_command_gets_its_folder_and_input_and_gives_its_output(self):
        folder = Path(tempfile.mkdtemp()).resolve()
        done = module._call(["sh", "-c", 'pwd; cat; echo "$GIT_TERMINAL_PROMPT"; echo no >&2; exit 3'], folder, stdin="given\n")
        self.assertEqual((done.returncode, done.stdout, done.stderr), (3, f"{folder}\ngiven\n0\n", "no\n"))

    def test_a_command_that_cant_start_is_exit_1_with_the_reason(self):
        done = module._call(["/no/such/command"])
        self.assertEqual((done.returncode, done.stdout), (1, ""))
        self.assertIn("No such file", done.stderr)

    def test_a_call_past_its_limit_ends_with_all_it_started(self):
        mark = Path(tempfile.mkdtemp()) / "group"
        with mock.patch.object(module, "TOKEN_SECONDS", 1), mock.patch.object(shell, "_note_slow"):
            done = module._call(["sh", "-c", f"echo $$ > {mark}; sleep 30 & wait"])
        self.assertEqual((done.returncode, done.stderr), (1, "sh -c ran past 1 seconds"))
        self.assertEqual(landing.running({mark.read_text().strip()}), [])


if __name__ == "__main__":
    unittest.main()
