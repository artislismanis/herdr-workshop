"""`merge` waits for the checks of a draft rather than refusing the person, so a draft that only they can merge is told once."""

import isolation  # noqa: F401
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import test_principal_wait as waits  # noqa: E402  a module, so its tests don't run again here


class DraftOnlyChecks(waits.Ready):
    def draft(self, **repo):
        self.allow("S-medium", **repo)  # the PR is S-low, so only the person can merge it
        self.engine.tools.pr_state = lambda url, fresh=False: {"reviewDecision": "APPROVED", "isDraft": True, "baseRefName": "main"}

    def test_a_draft_whose_required_check_starts_on_leaving_draft_is_told_once(self):
        self.draft()
        self.engine.tools.required_checks = lambda url, branch: ["test", "e2e"]
        self.assertEqual(self.hear(100), [0])

    def test_a_draft_whose_required_check_is_skipped_until_then_is_told_once(self):
        self.draft(commands={"touched": "pytest {files}"})
        self.health["checks"] = [{"name": "test", "state": "SKIPPED"}, {"name": "lint", "state": "SUCCESS"}]
        self.assertEqual(self.hear(100), [0])


for name in [name for name in dir(waits.Ready) if name.startswith("test_") and name not in vars(DraftOnlyChecks)]:
    setattr(DraftOnlyChecks, name, None)


if __name__ == "__main__":
    unittest.main()
