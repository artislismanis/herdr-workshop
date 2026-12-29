"""A line that shows nothing is no release step: docs/how-to/deploy.md."""

import isolation  # noqa: F401
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from workshop.engine_after_merge import AfterMerge  # noqa: E402


class EmptyLines(unittest.TestCase):
    def test_a_line_that_shows_nothing_opens_no_gate(self):
        source = SimpleNamespace(get=lambda key: SimpleNamespace(body="", description=None))
        engine = SimpleNamespace(source_for=lambda run: source)
        for under in ("None.\n\n---", "-", "<!-- none -->"):
            with self.subTest(under):
                body = f"## Release steps\n### On prod\n{under}\n"
                steps, _ = AfterMerge._release_steps(engine, SimpleNamespace(key="1"), {"body": body})
                self.assertEqual(steps, [])


if __name__ == "__main__":
    unittest.main()
