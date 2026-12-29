"""A typed no that names the item takes its unused go back, whatever else the message says. features/typed_go.md."""

import isolation  # noqa: F401
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import test_typed_go as typed  # noqa: E402

PASTE = '<pasted_content id="a">\nline one\nline two\n</pasted_content>'


class ANoInALongerMessage(typed.Typed):
    def test_a_no_beside_other_words_or_a_paste_takes_the_go_back(self):
        for no in ("#7 is broken, don't queue #7", "please don't queue #7", "No. Don't queue #7", "don't queue #8 and #7", "no #8, #7", f"don't queue #7, see this:\n{PASTE}"):
            with self.subTest(no):
                self.source.held = ["size-l", "risk-high"]
                self.type("queue #7")
                self.assertEqual(len(self.files()), 1)
                self.type(no)
                self.assertEqual(self.files(), [])
                self.refuses()


if __name__ == "__main__":
    unittest.main()
