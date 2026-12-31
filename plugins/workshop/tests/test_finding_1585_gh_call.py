import isolation  # noqa: F401
import contextlib
import os
import signal
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

import test_doctor_landing as landing

# The source check makes one call through _call, which stands for a gh call that hangs.
HANGS = """def source_check(name, *rest):
    module._call(["sh", "-c", "echo $$ > " + sys.argv[1] + "; exec sleep 30"])
    return module.Result(name, True)
module.source_check = source_check
"""


class WaitingCall(unittest.TestCase):
    def test_a_ctrl_c_to_doctor_alone_ends_a_waiting_call(self):
        mark = Path(tempfile.mkdtemp()) / "call"
        code = landing.STUBBED.replace("show_doctor({", HANGS + "show_doctor({").replace('{"preflight": sys.argv[1]}', "{}")
        env = os.environ | {"PYTHONPATH": str(landing.PLUGIN)}
        process = subprocess.Popen([sys.executable, "-c", code, str(mark), landing.checkout()], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, env=env)
        self.addCleanup(process.wait)
        self.addCleanup(process.kill)
        deadline = time.monotonic() + 20
        while not (mark.exists() and mark.read_text().strip()):
            self.assertLess(time.monotonic(), deadline, "the call never started")
            time.sleep(0.02)
        self.addCleanup(self.end, int(mark.read_text()))
        process.send_signal(signal.SIGINT)
        process.wait(timeout=10)

    def end(self, pid: int) -> None:
        with contextlib.suppress(ProcessLookupError):
            os.kill(pid, signal.SIGKILL)


if __name__ == "__main__":
    unittest.main()
