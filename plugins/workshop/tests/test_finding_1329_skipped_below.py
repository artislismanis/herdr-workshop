"""A required check skipped on a layer below stops the Principal alone, so that head is told once."""

import isolation  # noqa: F401
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import test_principal_wait as waits  # noqa: E402  a module, so its tests don't run again here


class SkippedBelow(waits.Ready):
    def test_a_required_check_skipped_below_is_told_once(self):
        tools, lower = self.engine.tools, f"{waits.PR[:-1]}8"
        self.allow("S-low")
        tools.open_below = lambda url: [{"html_url": lower}] if url == waits.PR else []
        tools.closes = lambda url: {"8": ["S", "low"]}
        tools.pr_state = lambda url, fresh=False: {"reviewDecision": "APPROVED", "isDraft": False, "baseRefName": "main" if url == lower else "layer1"}
        tools.checks = lambda url: ("low", [{"name": "test", "state": "SKIPPED"}])
        tools.open_threads = lambda url: 0
        tools.in_stack = lambda url: True
        tools.stack_base = lambda url: "main"
        tools.required_checks = lambda url, branch: ["test"] if branch == "main" else []
        self.assertEqual(self.hear(100), [0])


for name in [name for name in dir(waits.Ready) if name.startswith("test_") and name not in vars(SkippedBelow)]:
    setattr(SkippedBelow, name, None)


if __name__ == "__main__":
    unittest.main()
