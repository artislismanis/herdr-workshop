import isolation  # noqa: F401
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from workshop.features import question_guard  # noqa: E402


class BoxPreview(unittest.TestCase):
    def test_a_box_with_more_text_in_a_preview_is_refused(self):
        lines = ["r/1 [00000000]", "Queue r/1?"]
        options = [("Queue r/1", "starts once there is room"), ("Not now", "asks again later")]
        question = {"question": "\n".join(lines), "options": [{"label": label, "description": beside} for label, beside in options]}
        self.assertFalse(question_guard.lacks(question, lines, options))
        question["options"][0]["preview"] = "This starts nothing."
        self.assertTrue(question_guard.lacks(question, lines, options))


if __name__ == "__main__":
    unittest.main()
