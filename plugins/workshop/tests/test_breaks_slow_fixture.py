"""A run on broken code that ends at its time limit proves nothing by itself: features/breaks.md."""

import isolation  # noqa: F401
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from workshop import breaking  # noqa: E402
from workshop.breaking import MISSED, NOTICED, RED, SLOW, UNTRIED, Break, Change  # noqa: E402
from test_breaking import COMMANDS, Repo  # noqa: E402


class SlowFixture(Repo):
    def test_a_test_that_asserts_nothing_never_counts_as_noticing_in_this_round_or_the_next(self):
        self.write("access.py", 'ADMIN = "root"\n\ndef allowed(user):\n    if user != ADMIN:\n        return False\n    return True\n')
        self.write("tests/test_access.py", """
            import time

            import pytest
            from access import allowed

            @pytest.fixture(scope="module")
            def database():
                time.sleep(10)

            def test_first(database):
                pass

            def test_allowed(database):
                allowed("guest")
            """)
        job = self.job()
        # A limit of 3 seconds with no start-up time in it, as a busy machine would lift it past the fixture.
        with mock.patch.object(breaking, "SPARE", 3.0), mock.patch.object(breaking.Tests, "normal", lambda tests, picked: sum(tests.results[test][1] for test in picked)):
            result = breaking.breaks(job)
        tried = {one.what: (one.result, one.why) for one in result["breaks"] if one.why != breaking.NO_TEST}
        late = (UNTRIED, "its tests ran past their time limit")
        self.assertEqual(tried, {"`allowed` does nothing": late, "check taken out: `if user != ADMIN` made `if False`": late, "`return False` made `return True`": late}, breaking.render(result))

        last, _ = breaking.load(Path(job["out"]))
        found, _ = breaking.changes(self.repo, breaking.changed(self.repo, self.base, job["tree"]), COMMANDS)
        breaking._carry(self.repo, job["tree"], last, found, [])
        self.assertNotIn(NOTICED, [change.found.result for change in found])


class AfterATimeout(unittest.TestCase):
    """What the runs after it say of a break whose tests ran out of time."""

    TEST = "tests/test_a.py::test_a"

    def outcome(self, code, rows=(), proven=(), again=()):
        with tempfile.TemporaryDirectory() as folder:
            target = Path(folder) / "a.py"
            target.write_bytes(b"whole")
            tests = breaking.Tests(COMMANDS)
            tests.pattern, tests.results = {"tests/test_a.py": next(iter(COMMANDS))}, {self.TEST: (True, 1.0)}
            told, seen = [], {(test,) for test in proven}
            change = Change(Break("a.py", 1, "a break", "k"), range(1, 2), True, b"broken")
            job = tests.trial(change, [self.TEST], seen, lambda one, *result: told.append(result))(Path(folder))
            broken = next(job)
            self.assertEqual(target.read_bytes(), b"broken")
            whole = job.send((None, [], 13.0))
            self.assertEqual((target.read_bytes(), whole.timeout), (b"whole", broken.timeout))
            answers = [(code, list(rows), 1.0), *((one, [], 1.0) for one in again)]
            for answer in answers[:-1]:
                self.assertEqual((job.send(answer), target.read_bytes()), (broken, b"broken"))
            with self.assertRaises(StopIteration):
                job.send(answers[-1])
            return told, (self.TEST,) in seen

    def test_tests_that_hang_again_after_a_pass_with_nothing_broken_noticed_it(self):
        self.assertEqual(self.outcome(0, again=[None]), ([(NOTICED, "its tests hung")], True))

    def test_tests_that_pass_on_the_broken_code_once_a_slow_fixture_is_ready_did_not_notice_it(self):
        self.assertEqual(self.outcome(0, again=[0]), ([(MISSED, "")], True))

    def test_tests_that_run_out_of_time_with_nothing_broken_prove_nothing(self):
        self.assertEqual(self.outcome(None), ([(UNTRIED, SLOW)], False))

    def test_tests_that_fail_with_nothing_broken_prove_nothing(self):
        self.assertEqual(self.outcome(1, [["=", self.TEST, False, 1.0]]), ([(UNTRIED, RED)], False))

    def test_a_pass_on_another_copy_does_not_stand_in_for_the_second_run(self):
        self.assertEqual(self.outcome(None, proven=[self.TEST]), ([(UNTRIED, SLOW)], False))


if __name__ == "__main__":
    unittest.main()
