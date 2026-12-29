"""A release step said twice stays twice in the list a gate waits on: features/question_guard.md."""

import isolation  # noqa: F401
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from workshop.engine_after_merge import AfterMerge  # noqa: E402


class ReleaseListRepeat(unittest.TestCase):
    def test_a_step_said_under_two_headings_is_listed_twice(self):
        source = SimpleNamespace(get=lambda key: SimpleNamespace(body="", description=None))
        engine = SimpleNamespace(source_for=lambda run: source)
        body = "## Release steps\n\n### On preprod\n- Restart it.\n\n### On prod\n- Restart it.\n"
        steps, _ = AfterMerge._release_steps(engine, SimpleNamespace(key="1"), {"body": body})
        self.assertEqual(steps.count("- Restart it."), 2, steps)


if __name__ == "__main__":
    unittest.main()
