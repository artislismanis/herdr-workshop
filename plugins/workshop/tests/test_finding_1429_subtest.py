"""A test that fails in a `subTest` on the base and on the PR alike holds the run: features/red_base.md."""
import isolation  # noqa: F401
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import test_red_base as red  # noqa: E402

TEST = "plugins/workshop/tests/test_reason_code.py::EachPlace::test_each_stop_gives_a_code"


def lines(said):
    """As pytest 9.2.0 writes a test whose `subTest` fails twice."""
    return ["##[group]Run pytest", f"SUBFAILED{said.format(1)} {TEST} - AssertionError: 1 != 0", f"SUBFAILED{said.format(2)} {TEST} - AssertionError: 2 != 0", "========================= 2 failed, 4843 passed in 500.00s (0:08:19) ==========================", "##[error]Process completed with exit code 1."]


class ASubTest(red.Held):
    def test_a_failed_sub_test_on_both_sides_holds_the_run(self):
        for said in ("(i='{}')", "[a row] (i='{}')", "[| `a` | row [{}] |]"):
            with self.subTest(said=said):
                self.setUp()
                run = self.at_ci()
                self.base_red(lines=lines(said))
                self.pr_red(lines=lines(said))
                run = self.later(run)
                self.assert_waits(run)
                self.assertIn(TEST, run.held)


if __name__ == "__main__":
    unittest.main()
