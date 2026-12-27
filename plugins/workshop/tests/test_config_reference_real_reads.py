"""A new key at a config read the code has today fails the test of the config page."""

import isolation  # noqa: F401
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

PLUGIN = Path(__file__).resolve().parents[1]
READS = (
    ("doctor.py", 'repo.get("base", "main"), runs', 'repo.get("brand_new", "main"), runs'),
    ("launch.py", 'isinstance(table["budget_stop"], bool)', 'isinstance(table["brand_new"], bool)'),
    ("launch.py", 'any("pipeline" in repo for repo in repos)', 'any("brand_new" in repo for repo in repos)'),
    ("features/design_note.py", 'table.get("rounds", ROUNDS)', 'table.get("brand_new", ROUNDS)'),
    ("pipeline.py", 'STEP_KEYS = {"id",', 'STEP_KEYS = {"brand_new", "id",'),
    ("pipeline.py", 'set(trial) - {"model",', 'set(trial) - {"brand_new", "model",'),
)


class RealReads(unittest.TestCase):
    def test_a_new_key_at_a_real_read_fails_the_check(self):
        for file, old, new in READS:
            with self.subTest(file=file, read=new), tempfile.TemporaryDirectory() as folder:
                plugin = Path(folder) / "plugins/workshop"
                shutil.copytree(PLUGIN, plugin, ignore=shutil.ignore_patterns("__pycache__"))
                shutil.copytree(PLUGIN.parents[1] / "docs", Path(folder) / "docs")
                code = plugin / "workshop" / file
                text = code.read_text(encoding="utf-8")
                self.assertIn(old, text, "the read moved, so point this case at where it is now")
                code.write_text(text.replace(old, new, 1), encoding="utf-8")
                done = subprocess.run(
                    [sys.executable, "-m", "unittest", "test_config_reference"],
                    cwd=plugin,
                    env=os.environ | {"PYTHONPATH": ".:tests", "PYTHONDONTWRITEBYTECODE": "1"},
                    capture_output=True,
                    text=True,
                )
                self.assertNotEqual(done.returncode, 0, "the check passed with a key the page leaves out")
                self.assertIn("brand_new", done.stderr)


if __name__ == "__main__":
    unittest.main()
