"""A call that hangs ends by itself. Apart from test_call_limits.py, so it runs on code with no limit too."""

import isolation  # noqa: F401
import contextlib
import io
import os
import signal
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from workshop import shell


def alive(pid):
    try:
        return Path(f"/proc/{pid}/stat").read_text().rpartition(")")[2].split()[0] != "Z"
    except OSError:
        return False


class Hangs(unittest.TestCase):
    def test_a_call_that_names_no_limit_ends_at_the_default_with_all_it_started(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        hanging = f"sleep 8 & echo $! > {root}/child.pid; echo $$ > {root}/command.pid; wait"
        with mock.patch.object(shell, "LIMIT", 0.5, create=True), contextlib.redirect_stderr(io.StringIO()), self.assertRaisesRegex(shell.ToolError, r"^sh -c ran past 0\.5 seconds$"):
            shell.run("sh", "-c", hanging)
        pids = [int((root / f"{name}.pid").read_text()) for name in ("command", "child")]
        self.addCleanup(lambda: [os.kill(pid, signal.SIGKILL) for pid in pids if alive(pid)])
        end = time.monotonic() + 30
        while any(map(alive, pids)) and time.monotonic() < end:
            time.sleep(0.01)
        self.assertEqual([pid for pid in pids if alive(pid)], [])


if __name__ == "__main__":
    unittest.main()
