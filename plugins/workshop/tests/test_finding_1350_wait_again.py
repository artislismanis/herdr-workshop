import isolation  # noqa: F401
import unittest

from test_delivery_dashboard import HOUR, by_kind, sent


class SetWaitingAgain(unittest.TestCase):
    def test_a_stop_ends_where_workshop_sets_the_run_waiting_again(self):
        log = [
            sent("stop", 1, 0),
            sent("later", 1, HOUR, step="after-merge", until=24 * HOUR),
            sent("claimed", 2, 9 * HOUR),
        ]
        self.assertEqual(by_kind(log), {"Waiting on you": 1})


if __name__ == "__main__":
    unittest.main()
