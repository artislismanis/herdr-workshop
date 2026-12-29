"""A closing line workshop adds opens no block in a markdown viewer: docs/how-to/deploy.md."""

import isolation  # noqa: F401
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from workshop.engine_after_merge import AfterMerge  # noqa: E402


def listed(text):
    source = SimpleNamespace(get=lambda key: SimpleNamespace(body="", description=None))
    engine = SimpleNamespace(source_for=lambda run: source)
    return AfterMerge._release_steps(engine, SimpleNamespace(key="1"), {"body": f"## Release steps\n{text}"})[0]


class IndentedFence(unittest.TestCase):
    def test_a_block_opened_on_a_list_line_and_closed_gets_no_added_line(self):
        steps = listed("- ```sh\n  restart\n  ```\n\n### On prod\nCheck it.\n")
        self.assertEqual(steps[-1], "Check it.", steps)

    def test_no_line_at_the_margin_closes_a_block_indented_under_a_step(self):
        steps = listed("- Run this:\n  ```sh\n  restart\n\n### On prod\n- Check it.\n")
        self.assertNotIn("```", steps, steps)


if __name__ == "__main__":
    unittest.main()
