import isolation  # noqa: F401
import os
import subprocess
import tempfile
import unittest
import venv
from pathlib import Path

PLUGIN = Path(__file__).resolve().parents[1]


class WithoutPytest(unittest.TestCase):
    def test_the_tests_of_repeated_classes_pass_where_pytest_is_not_installed(self):
        bare = Path(tempfile.mkdtemp())
        venv.create(bare, symlinks=True)
        env = {**os.environ, "PYTHONPATH": f".{os.pathsep}tests"}
        done = subprocess.run([bare / "bin" / "python", "-m", "unittest", "test_repeated_classes"], cwd=PLUGIN, env=env, capture_output=True, text=True)
        self.assertEqual(done.returncode, 0, done.stderr[-2000:])


if __name__ == "__main__":
    unittest.main()
