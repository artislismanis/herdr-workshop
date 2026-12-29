"""A heading over no step is no release step: docs/how-to/deploy.md."""

import isolation  # noqa: F401
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from workshop.engine_after_merge import AfterMerge  # noqa: E402


class BareHeading(unittest.TestCase):
    def test_a_heading_over_none_opens_no_gate(self):
        source = SimpleNamespace(get=lambda key: SimpleNamespace(body="", description=None))
        engine = SimpleNamespace(source_for=lambda run: source)
        body = "## Release steps\n### On prod\nNone.\n"
        steps, _ = AfterMerge._release_steps(engine, SimpleNamespace(key="1"), {"body": body})
        self.assertEqual(steps, [])


if __name__ == "__main__":
    unittest.main()
