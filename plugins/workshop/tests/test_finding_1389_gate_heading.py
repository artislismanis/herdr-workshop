"""The gate brief lists no heading with no step under it: docs/how-to/deploy.md."""

import isolation  # noqa: F401
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from workshop.gate_background import release_steps  # noqa: E402


class BriefHeading(unittest.TestCase):
    def test_a_heading_over_none_is_no_step_in_the_brief(self):
        with tempfile.TemporaryDirectory() as found:
            folder = Path(found)
            (folder / "build.md").write_text("## Release steps\n### On preprod\nNone.\n\n### On prod\n- Restart it.\n", encoding="utf-8")
            (folder / "release.md").write_text("# Release steps\n\n### On prod\n- Restart it.\n", encoding="utf-8")
            said = release_steps(SimpleNamespace(pr=""), folder)
        self.assertNotIn("On preprod", "\n".join(said))


if __name__ == "__main__":
    unittest.main()
