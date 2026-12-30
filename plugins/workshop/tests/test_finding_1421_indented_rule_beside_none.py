"""The landing engine and the gate brief agree on a release step: docs/how-to/deploy.md."""

import isolation  # noqa: F401
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from workshop.engine_after_merge import _steps_by_heading  # noqa: E402
from workshop.gate_background import release_steps  # noqa: E402


class IndentedRule(unittest.TestCase):
    def test_both_callers_agree_beside_none(self):
        under = ["    ---", "None."]
        with tempfile.TemporaryDirectory() as folder:
            Path(folder, "build.md").write_text("## Release steps\n\n" + "\n".join(under) + "\n")
            said = release_steps(SimpleNamespace(pr=""), Path(folder))
        listed = any(line.startswith("Release step ") for line in said)
        self.assertEqual(listed, bool(_steps_by_heading([under])))


if __name__ == "__main__":
    unittest.main()
