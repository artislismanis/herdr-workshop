import isolation  # noqa: F401
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from workshop.covering import commands  # noqa: E402
from workshop.tools import Tools  # noqa: E402


class ChangedTests(unittest.TestCase):
    def test_qa_starts_when_2000_test_files_changed(self):
        work = Path(tempfile.mkdtemp())
        (work / "py").mkdir()
        tests = [f"py/test_engine_covered_by_many_files_{number:04}.py" for number in range(2000)]
        for path in tests:
            (work / path).write_text("", encoding="utf-8")
        got = commands(work, {"py/test_*.py": "echo ran {files}"}, {"py/test_*.py": tests}, tests)
        report, finished = work / "qa.md", work / "qa.exit"
        Tools().start_command(["true", *got], work, report, finished)
        # The command leads its own session, so this waits for the child that start_command made.
        subprocess.run(["sh", "-c", 'until [ -s "$1" ]; do sleep 0.05; done', "sh", str(finished)], check=True, timeout=60)
        self.assertEqual(finished.read_text(encoding="utf-8").strip(), "0")
        self.assertIn(tests[-1], report.read_text(encoding="utf-8"))
