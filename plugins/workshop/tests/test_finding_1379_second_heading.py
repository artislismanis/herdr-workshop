"""Two release steps headings in a row both count: docs/how-to/deploy.md."""

import isolation  # noqa: F401
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from workshop.engine_after_merge import AfterMerge  # noqa: E402


class SecondHeading(unittest.TestCase):
    def test_a_step_under_a_second_heading_right_after_the_first_is_listed(self):
        source = SimpleNamespace(get=lambda key: SimpleNamespace(body="", description=None))
        engine = SimpleNamespace(source_for=lambda run: source)
        body = "## Release steps\n- One\n## Release steps\n- Two\n"
        steps, _ = AfterMerge._release_steps(engine, SimpleNamespace(key="1"), {"body": body})
        self.assertIn("- Two", steps)


if __name__ == "__main__":
    unittest.main()
