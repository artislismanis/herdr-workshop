"""SIGTERM to a tick while a command is starting: features/call_limits.md."""

import isolation  # noqa: F401
import contextlib
import os
import random
import signal
import subprocess
import time
import unittest
from pathlib import Path

import test_call_limits
from test_call_limits import alive, until
from workshop import shell

# In the tick: a start that waits, before the command exists or after, until the test says go.
SLOW_STARTS = """
import threading, time
from pathlib import Path
real = subprocess.Popen
class Slow(real):
    def __init__(self, argv, *args, **kwargs):
        before = "before" in argv[-1]
        if before:
            self.wait_here()
        super().__init__(argv, *args, **kwargs)
        if not before:
            self.wait_here()
    def wait_here(self):
        Path(f"starting.{threading.get_native_id()}").touch()
        while not Path("go").exists():
            time.sleep(0.01)
subprocess.Popen = Slow
"""
# In the tick: a SIGTERM that another thread takes doesn't wake the main thread, so it wakes itself.
STAY_AWAKE = "while True:\n        time.sleep(0.05)"


class Starting(test_call_limits.Case):
    ticking = test_call_limits.Killed.ticking

    def sigterm_at(self, tick, starts, at_the_starter=False):
        """SIGTERM once `starts` commands are being started, then lets them go on."""
        until(lambda: len(list(self.root.glob("starting.*"))) == starts)
        starter = int(next(self.root.glob("starting.*")).suffix[1:])
        os.kill(starter if at_the_starter else tick.pid, signal.SIGTERM)  # Linux hands it to the thread of that number
        time.sleep(0.2)  # for the signal to be handled while the starts still wait
        (self.root / "go").touch()
        self.assertEqual(tick.wait(timeout=30), -signal.SIGTERM)

    def tick_that_runs(self, call):
        return self.ticking(f"{SLOW_STARTS}\nwith shell.ends_on_sigterm():\n    {call}\n    {STAY_AWAKE}")

    def test_a_command_started_as_sigterm_arrives_ends_with_the_tick(self):
        tick = self.tick_that_runs(f"shell.run('sh', '-c', {self.hanging()!r}, timeout=60)")
        self.sigterm_at(tick, 1)
        self.assert_ended()

    def test_so_does_one_started_by_another_thread(self, at_the_starter=False):
        tick = self.tick_that_runs(f"threading.Thread(target=shell.run, args=('sh', '-c', {self.hanging()!r}), kwargs={{'timeout': 60}}).start()")
        self.sigterm_at(tick, 1, at_the_starter)
        self.assert_ended()

    def test_and_where_that_thread_is_the_one_sigterm_reaches(self):
        self.test_so_does_one_started_by_another_thread(at_the_starter=True)

    def assert_ended(self):
        """The command is killed with its child. One killed before it wrote a number has none to check."""
        for file in self.root.glob("*.pid"):
            if number := file.read_text().strip():
                until(lambda: not alive(int(number)))
        until(lambda: not self.running(str(self.root)))

    @staticmethod
    def running(marker):
        """The processes, of the tick and of what it started, whose command line holds `marker`."""
        found = []
        for line in Path("/proc").glob("[0-9]*/cmdline"):
            with contextlib.suppress(OSError):
                if marker.encode() in line.read_bytes() and alive(line.parent.name):
                    found.append(int(line.parent.name))
        return found

    def test_sigterm_as_a_command_fails_to_start_still_ends_the_tick(self):
        for thread in (False, True):
            with self.subTest(thread=thread):
                for file in (*self.root.glob("starting.*"), self.root / "go"):
                    file.unlink(missing_ok=True)
                call = "shell.run('/no/such/command', 'before', timeout=60)"
                if thread:
                    call = f"threading.Thread(target=lambda: {call}).start()"
                self.sigterm_at(self.tick_that_runs(call), 1)

    def test_no_command_with_a_limit_outlives_the_tick_however_its_start_falls(self):
        """A rule that always holds, over generated mixes of threads, points of a start and times of the signal."""
        chance = random.Random(1796)
        self.addCleanup(lambda: [os.kill(pid, signal.SIGKILL) for pid in self.running(str(self.root))])
        for case in range(40):
            starts = [(chance.choice(("before", "after")), chance.uniform(0, 0.05), chance.random() < 0.15) for _ in range(chance.randrange(1, 5))]
            on_main, delay = chance.random() < 0.5, chance.uniform(0, 0.08)
            with self.subTest(case=case, starts=starts, on_main=on_main, delay=delay):
                (self.root / "ready").unlink(missing_ok=True)
                tick = self.ticking(f"""
import threading, time, random
from pathlib import Path
real = subprocess.Popen
class Slow(real):
    def __init__(self, argv, *args, **kwargs):
        point, pause = argv[-1].split()[-2:]
        if point == "before":
            time.sleep(float(pause))
        super().__init__(argv, *args, **kwargs)
        if point == "after":
            time.sleep(float(pause))
subprocess.Popen = Slow
def start(point, pause, fails):
    command = '/no/such/command' if fails else 'sh'
    try:
        shell.run(command, '-c', 'sleep 60; : ' + {str(self.root)!r} + ' ' + point + ' ' + str(pause), timeout=60)
    except FileNotFoundError:
        pass
starts = {starts!r}
with shell.ends_on_sigterm():
    Path('ready').touch()
    mine = starts.pop() if {on_main!r} else None
    for each in starts:
        threading.Thread(target=start, args=each).start()
    if mine:
        start(*mine)
    {STAY_AWAKE}
""")
                until(lambda: (self.root / "ready").exists())
                time.sleep(delay)
                tick.terminate()
                self.assertEqual(tick.wait(timeout=30), -signal.SIGTERM)
                until(lambda: not self.running(str(self.root)), seconds=10)

    def test_a_command_starts_with_sigterm_as_it_was_and_still_ends_on_it(self):
        with shell.ends_on_sigterm():
            masks = shell.run("grep", "-E", "^Sig(Blk|Ign)", "/proc/self/status", timeout=30)
            for line in masks.splitlines():
                self.assertEqual(int(line.split()[1], 16) & 1 << signal.SIGTERM - 1, 0, line)
            with self.assertRaises(shell.ToolError):
                shell.run("sh", "-c", "kill -TERM $$; echo survived", timeout=30)
        self.assertEqual(len(masks.splitlines()), 2)


if __name__ == "__main__":
    unittest.main()
