"""The gate brief numbers no heading whose steps are all listed already: features/question_guard.md."""

import isolation  # noqa: F401
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from workshop.gate_background import release_steps  # noqa: E402


class BareHeading(unittest.TestCase):
    def test_a_heading_whose_steps_are_listed_already_is_left_out(self):
        with tempfile.TemporaryDirectory() as found:
            folder = Path(found)
            (folder / "build.md").write_text("## Release steps\n### On prod\n- Restart it.\n", encoding="utf-8")
            (folder / "release.md").write_text("# Release steps\n\n### On prod\n- Restart it.\n## More release steps\n- Restart it.\n", encoding="utf-8")
            said = release_steps(SimpleNamespace(pr=""), folder)
        self.assertNotIn("More release steps", "\n".join(said))


if __name__ == "__main__":
    unittest.main()
