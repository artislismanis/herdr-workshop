"""A line of talk that starts with an item is other words, so a go beside it saves nothing. features/typed_go.md."""

import isolation  # noqa: F401
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import test_typed_go as typed  # noqa: E402


class BesideTalk(typed.Typed):
    def test_a_go_beside_a_line_of_talk_on_an_item_is_never_saved(self):
        """Work item 8 waits at no gate, and 1 does. None of the words is an option of it."""
        self.gate()
        self.numbers["o/r", "8"] = self.numbers["o/r", "9"] = typed.OPEN
        for text in ("queue #7\n#8 has to go in first", "#8 must land before this\nqueue #7", "approve #1\n#8 has to go in first", "queue #7\n#1 needs a look first"):
            with self.subTest(text):
                said = self.type(text)
                self.assertNotIn("is saved", said)
                self.assertEqual(self.files(), [])
        for text in ("queue #7\n#1 accept it", "queue #7"):  # goes and nothing else still count
            self.assertIn("go on r/7 is saved", self.type(text))


if __name__ == "__main__":
    unittest.main()
