"""`lead` in prose and in code means the Lead, never the Operator or the Principal."""

import isolation  # noqa: F401
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
STALE = (
    ("plugins/workshop/workshop/learn.py", "as lead imports"),
    ("plugins/workshop/workshop/stopcards.py", "lead = [], operator_cards("),
    ("plugins/workshop/workshop/engine_interventions.py", "the lead's proposals"),
    ("docs/reference/board.md", "the lead card"),
    ("plugins/workshop/tests/test_follow_ups_acceptance.py", "The lead drafts"),
)


class Words(unittest.TestCase):
    def test_nothing_calls_the_operator_the_lead(self):
        self.assertEqual([path for path, said in STALE if said in (REPO / path).read_text(encoding="utf-8")], [])


if __name__ == "__main__":
    unittest.main()
