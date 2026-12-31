"""A wait of the Principal goes to the work item through the same guards as a wait of the person: features/asks.md, Who settles each one."""

import isolation  # noqa: F401
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from fakes import Case  # noqa: E402
from workshop import owners  # noqa: E402
from workshop.engine import Engine  # noqa: E402
from workshop.features import principal_wait  # noqa: E402

CODES = ("question", "denied", "broken", "rounds", "conflict", "failed")
QUESTION = "Ask: Should tests/test_lock.py::test_locks pass?\nWhy now: It fails.\nOption 1: Yes.\nRecommendation: 1, it is right."


class Comments(Case):
    def waits(self, code, live, outward=""):
        self.setUp()
        run = self.start()
        folder = self.kept() / "hidden-tests"
        folder.mkdir()
        run.hidden_entries = [{"line": 1, "files": ["tests/test_lock.py"], "test": "tests/test_lock.py::test_locks"}]
        before, noted = len(self.source.reports), len(self.tools.notes)
        with mock.patch.object(owners, "principal_live", return_value=live), mock.patch.object(principal_wait, "at_work", return_value=True), mock.patch.object(Engine, "_outward", return_value=outward):
            self.engine._wait(run, QUESTION, code)
        return " ".join(map(str, self.source.reports[before:])), self.tools.notes[noted:]

    def test_no_wait_puts_a_hidden_test_or_the_words_of_a_denied_agent_on_the_work_item(self):
        for code in CODES:
            for live in (True, False):
                for outward in ("", "The agent has a question."):
                    with self.subTest(code=code, live=live, outward=outward):
                        said, notes = self.waits(code, live, outward)
                        self.assertNotIn("test_locks", said)
                        self.assertIn(outward or "names a hidden test", said)
                        self.assertNotIn("proof for each step", said)
                        self.assertEqual(bool(notes), not live, "only a wait of yours sends a notice")


if __name__ == "__main__":
    unittest.main()
