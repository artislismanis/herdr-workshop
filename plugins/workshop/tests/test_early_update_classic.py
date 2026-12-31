"""Classic protection with required checks and no up-to-date rule gets no early update: features/early_update.md."""

import isolation  # noqa: F401
import unittest
from unittest import mock

from test_early_pr import BLOCKS
from test_early_update import Update
from workshop.shell import ToolError


def classic(*argv, **_):
    """GitHub's answers for a base that asks for a check, not for an up-to-date branch."""
    asked = " ".join(argv)
    if "/rules/branches/main?" in asked:
        return []
    if asked.endswith("--json mergeStateStatus"):
        return {"mergeStateStatus": "BLOCKED"}  # the check hasn't passed
    if asked.endswith("/branches/main"):
        return {"protected": True, "protection": {"required_status_checks": {"contexts": ["test"]}}}
    raise ToolError("HTTP 404: Not Found")


class ClassicProtection(Update):
    def test_required_checks_with_no_up_to_date_rule_push_without_the_base(self):
        self.tools.up_to_date = False  # no ruleset asks either
        self.opened(moved=False)
        self.says("ai-review", BLOCKS)
        self.tools.move_base()
        with mock.patch("workshop.tools.run_json", classic):
            self.says("build")
        self.assertEqual((self.updates(), (self.tools.work / "other.py").exists()), ([], False), self.run_.reason)


if __name__ == "__main__":
    unittest.main()
