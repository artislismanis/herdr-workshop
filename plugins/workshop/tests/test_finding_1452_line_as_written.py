import isolation  # noqa: F401
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from workshop.features import asks  # noqa: E402


class LineAsWritten(unittest.TestCase):
    def test_a_line_of_a_question_from_the_principal_is_shown_as_written(self):
        for line in ("Size: 1,377 lines, well over the target.", "Title: not known whether users read it."):
            one = asks.Found("i", "lead", "Split it?", why_now=[line], options=[(1, "Yes", "", ""), (2, "No", "", "")], since="2026-11-01T10:00:00Z")
            self.assertEqual(one.shorts[0].below(), [f"Why it matters: {line}"])


if __name__ == "__main__":
    unittest.main()
