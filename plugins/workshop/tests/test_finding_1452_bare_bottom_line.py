import isolation  # noqa: F401
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from workshop import short  # noqa: E402
from workshop.stopcards import Ask  # noqa: E402


class BareBottomLine(unittest.TestCase):
    def test_a_bottom_line_that_only_names_an_option_is_no_recommendation(self):
        options = (("Close it: tidies the list, drops that work item", "approve", ""), ("Skip it: moves on, without this one", "send-to", ""))
        card = Ask("r/1", "Close 9?", ("Why: It keeps each row twice.", "Bottom line: Close it."), options, "Say what to do", "send-to")
        [part] = short.of_cards([card], True)
        self.assertEqual(part.advice(), [])


if __name__ == "__main__":
    unittest.main()
