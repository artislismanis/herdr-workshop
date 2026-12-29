"""A code block in the release steps closes before the next heading: docs/how-to/deploy.md."""

import isolation  # noqa: F401
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from workshop.engine_after_merge import AfterMerge  # noqa: E402
from workshop.review import fenced  # noqa: E402


class OpenBlock(unittest.TestCase):
    def test_a_dropped_closing_line_leaves_no_block_open(self):
        source = SimpleNamespace(get=lambda key: SimpleNamespace(body="", description=None))
        engine = SimpleNamespace(source_for=lambda run: source)
        for first in ("```sh", "```"):
            body = f"## Release steps\n### A\n{first}\nx\n```\n### B\n```\ny\n```\n### C\n- Restart it.\n"
            steps, _ = AfterMerge._release_steps(engine, SimpleNamespace(key="1"), {"body": body})
            self.assertNotIn(steps.index("### C"), fenced(steps), steps)


if __name__ == "__main__":
    unittest.main()
