"""The gate brief lists a step for a second place, though its words match one for the first: features/question_guard.md."""

import isolation  # noqa: F401
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from workshop.gate_background import release_steps  # noqa: E402


class SecondPlace(unittest.TestCase):
    def test_a_step_under_another_heading_of_the_list_is_listed(self):
        with tempfile.TemporaryDirectory() as found:
            folder = Path(found)
            (folder / "build.md").write_text("## Release steps\n### On prod\n- Restart it.\n", encoding="utf-8")
            (folder / "release.md").write_text("# Release steps\n\n### On preprod\n- Restart it.\n", encoding="utf-8")
            said = [line.partition(": ")[2] for line in release_steps(SimpleNamespace(pr=""), folder)]
        self.assertEqual(said, ["On prod", "Restart it.", "On preprod", "Restart it."])


if __name__ == "__main__":
    unittest.main()
