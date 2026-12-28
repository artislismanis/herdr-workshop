"""A read-only step restarted after a wait on a usage limit: docs/reference/safety.md, Limits."""

import isolation  # noqa: F401
import unittest

import test_early_reset


class RestartedAfterALimit(test_early_reset.EarlyReset):
    def test_the_wait_of_a_read_only_step_does_not_count_against_its_deadline(self):
        run = self.start()
        self.assertTrue(run.current.get("read_only"))
        self.cut(run=run)
        self.tools.statuses[test_early_reset.AGENT] = "gone"
        self.beat(100)
        self.beat(100, minutes=2880)
        run = self.beat(0)
        self.assertEqual((run.stands, run.phase), ("working", "prompted"), run.reason)


if __name__ == "__main__":
    unittest.main()
