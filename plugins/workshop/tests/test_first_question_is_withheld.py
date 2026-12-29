"""A question a reviewer asks in the turn that found an old security fault is posted without its words."""

import isolation  # noqa: F401
import unittest

import test_pre_existing_tests as base
from test_pre_existing import finding

MARK = "zanzibar"
CARD = f"Ask: Is the {MARK} known?\nWhy now: The export needs it.\nOption 1: Yes, and it stays.\nOption 2: No, and it goes.\nRecommendation: 1, I read the code.\n"


class Asked(base.Old):
    VISIBILITY = "PUBLIC"

    def test_in_the_first_round(self):
        self.start("ai-review")
        (self.folder / "ask.md").write_text(CARD, encoding="utf-8")
        self.turn(f"## Findings\n\n{finding(summary=f'Security: {MARK}')}VERDICT: PASS\n")
        self.assertEqual((self.run_.stands, MARK in self.run_.reason), ("wait", True))
        posted = "".join(path.read_text(encoding="utf-8") for path in self.inbox.rglob("*") if path.is_file())
        self.assertIn("Started", posted)
        self.assertNotIn(MARK, posted)


if __name__ == "__main__":
    unittest.main()
