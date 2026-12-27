import isolation  # noqa: F401
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from test_gate_pick_queue import Planning  # noqa: E402
from workshop.features import question_guard  # noqa: E402


class QueueBox(Planning):
    def test_the_box_of_a_queue_question_says_what_the_list_says(self):
        self.shares()  # a plan that lists its files, with no design talk
        [one] = self.questions()
        said = question_guard.check_work_item(self.engine, self.cfg, "r/7", [{}])[0]
        box = [line for line in said.partition("\nIts options:")[0].split("\n") if line and not line.startswith("r/7 [")]
        [part] = one.shorts
        self.assertEqual(box, [part.ask, *part.below()])


del Planning  # or its own tests would run here too


if __name__ == "__main__":
    unittest.main()
