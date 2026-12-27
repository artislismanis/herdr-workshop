"""A merge that `workshop merge` refuses to the Principal alone is told once for each head."""

import isolation  # noqa: F401
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import test_principal_wait as waits  # noqa: E402  a module, so its tests don't run again here
from workshop.engine_base import pr_key  # noqa: E402
from workshop.shell import ToolError  # noqa: E402


class MissedRefusals(waits.Ready):
    def test_a_second_check_that_says_not_safe_is_told_once(self):
        self.allow("S-medium", second_check=["medium"])
        self.rated = ["S", "medium"]
        self.store.write("second-checks.json", {pr_key(waits.PR): {"url": waits.PR, "head": "abc", "verdict": "not safe"}})
        self.assertEqual(self.hear(100), [0])

    def test_required_checks_that_cannot_be_read_are_told_once(self):
        def required_checks(url, branch):
            raise ToolError(f"{branch} requires whole workflows, whose checks can't be named before they start")

        self.allow("S-low")
        self.engine.tools.required_checks = required_checks
        self.assertEqual(self.hear(100), [0])


for name in [name for name in dir(waits.Ready) if name.startswith("test_") and name in dir(MissedRefusals) and name not in vars(MissedRefusals)]:
    setattr(MissedRefusals, name, None)


if __name__ == "__main__":
    unittest.main()
