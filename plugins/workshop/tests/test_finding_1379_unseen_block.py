"""Workshop closes no block that a markdown viewer doesn't open: docs/how-to/deploy.md."""

import isolation  # noqa: F401
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from workshop.engine_after_merge import AfterMerge  # noqa: E402

LATER = "## Release steps\n### On prod\n- Restart it.\n"


def listed(pr, work_item=""):
    source = SimpleNamespace(get=lambda key: SimpleNamespace(body=work_item, description=None))
    engine = SimpleNamespace(source_for=lambda run: source)
    return AfterMerge._release_steps(engine, SimpleNamespace(key="1"), {"body": pr})[0]


class UnseenBlock(unittest.TestCase):
    def test_no_added_line_turns_a_later_heading_into_code(self):
        with self.subTest("a fence inside a comment"):
            steps = listed("## Release steps\n<!--\n```\n-->\n- Check it.\n", LATER)
            self.assertLess(steps.count("```"), 2, steps)
        for name, text in {"a note between the step and the fence": "- Check it.\nNote:\n  ```sh\n", "a bare list mark": "-\n  ```sh\n  x\n"}.items():
            with self.subTest(name):
                steps = listed(f"## Release steps\n{text}### On prod\n- Restart it.\n")
                self.assertEqual(steps[-2:], ["### On prod", "- Restart it."], steps)


if __name__ == "__main__":
    unittest.main()
