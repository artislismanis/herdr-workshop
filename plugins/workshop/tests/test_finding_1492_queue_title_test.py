import isolation  # noqa: F401
import time
import unittest

import test_page
from workshop.features import asks, page


class QueueTitle(unittest.TestCase):
    setUp = test_page.Page.setUp
    engine = test_page.Page.engine
    cfg = test_page.Page.cfg

    def test_a_queue_question_names_its_work_item_once(self):
        one = asks.Found("queue|r/7", "queue", "Queue r/7: Seventh?", ref="r/7", holds_up="Only this work item waits.", since="2026-11-01T10:00:00Z")
        lines = page.needs_you(self.engine(), self.cfg(), [one], [], {}, lambda ref: f"{ref}: Seventh", time.time())
        self.assertEqual("\n".join(lines).count("Seventh"), 1, lines)


if __name__ == "__main__":
    unittest.main()
