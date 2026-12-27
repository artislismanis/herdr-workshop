import isolation  # noqa: F401
import unittest

from test_delivery_dashboard import HOUR, by_kind, green, sent


class OpenPr(unittest.TestCase):
    def test_an_open_pr_past_the_copilot_step_still_waits_to_merge(self):
        log = [
            green(1, 0),
            sent("step", 1, HOUR, step="copilot", state="running"),
            sent("step", 1, 2 * HOUR, step="copilot", state="done", verdict="PASS"),
            sent("claimed", 9, 10 * HOUR),
        ]
        self.assertEqual(by_kind(log), {"Waiting to merge": 10})


if __name__ == "__main__":
    unittest.main()
