import isolation  # noqa: F401
import os
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import unittest

BRIDGE = Path(__file__).resolve().parents[3] / "bin/win-bridge"


class LinksOpenOn(unittest.TestCase):
    def test_setup_names_only_the_sites_it_saved(self):
        with tempfile.TemporaryDirectory() as home:
            stubs = Path(home) / "stubs"
            stubs.mkdir()
            (stubs / "systemctl").write_text("#!/bin/sh\nexit 0\n")
            (stubs / "systemctl").chmod(0o755)
            with socket.socket() as s:
                s.bind(("127.0.0.1", 0))
                port = s.getsockname()[1]
            env = os.environ | {"HOME": home, "PATH": f"{stubs}{os.pathsep}{os.environ['PATH']}", "WIN_BRIDGE_PORT": str(port)}
            done = subprocess.run([sys.executable, str(BRIDGE), "setup", "github.com", "bad_host.example"], env=env, capture_output=True, text=True, timeout=60)
            self.assertEqual(done.returncode, 0, done.stderr)
            line = next(line for line in done.stdout.splitlines() if "Links open on:" in line)
            self.assertNotIn("bad_host.example", line.split("Links open on:")[1])


if __name__ == "__main__":
    unittest.main()
