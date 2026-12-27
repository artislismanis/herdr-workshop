import isolation  # noqa: F401
import unittest

from test_delivery_dashboard import HOUR, by_kind, sent


class Holds(unittest.TestCase):
    def test_a_hold_ends_when_the_run_goes_on_at_any_step(self):
        for step in ("qa", "proof", "ci", "pr-text", "ai-review", "security", "second-check", "second-ai-review"):
            with self.subTest(step=step):
                log = [sent("files_held", 1, 0), sent("step", 1, HOUR, step=step, state="running"), sent("claimed", 9, 10 * HOUR)]
                self.assertEqual(by_kind(log), {"Waiting on another run": 1})


if __name__ == "__main__":
    unittest.main()
