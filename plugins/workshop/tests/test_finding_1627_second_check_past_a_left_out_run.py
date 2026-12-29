"""A second check waits while the file of the run it reads can't be read."""

import isolation  # noqa: F401
import contextlib
import io
import unittest

import test_second_check
from workshop import tick


class SecondCheckPastALeftOutRun(test_second_check.Checks):
    def test_the_check_waits_for_the_file_and_then_gives_its_verdict(self):
        self.delivery()
        self.tick()
        (check,) = self.checks()
        (self.engine.store.files(check) / "check.md").write_text(test_second_check.SAFE, encoding="utf-8")
        self.tools.statuses[check.step_agent] = "idle"
        path = self.engine.store.path("repo", "DE-1")
        whole = path.read_bytes()
        path.write_text("{", encoding="utf-8")
        with contextlib.redirect_stdout(io.StringIO()):
            tick.advance_all(self.engine)
        self.assertEqual(self.engine.store.load("repo", check.key).stands, "working")
        path.write_bytes(whole)
        with contextlib.redirect_stdout(io.StringIO()):
            tick.advance_all(self.engine)
        self.assertEqual(self.engine.store.load("repo", check.key).how, "reviewed")


if __name__ == "__main__":
    unittest.main()
