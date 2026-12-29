"""A retry accepts no hooks where the stop on the screen is about something else."""

import isolation  # noqa: F401
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from workshop.shell import ToolError  # noqa: E402
from workshop.tick import resume_answers  # noqa: E402
import test_retry_hooks_person as hooks  # noqa: E402
from fakes import Case  # noqa: E402


class OtherStop(Case):
    change_hooks, run_main, now_at, accepted, stopped = (getattr(hooks.Stopped, name) for name in ("change_hooks", "run_main", "now_at", "accepted", "stopped"))

    def setUp(self):
        super().setUp()
        (self.root / "config.toml").write_text(f'[repos.repo]\npath = "{self.root}"\n', encoding="utf-8")
        self.full = False
        self.engine.full = lambda: self.full

    def other_stop(self, act):
        with mock.patch.object(self.engine, "_prepare", side_effect=ToolError("the disk is full")):
            act()
        run = self.now_at()
        self.assertEqual((run.stands, "disk is full" in run.reason, "hooks" in run.reason), ("stop", True, False), run.reason)
        code, _, err = self.run_main("retry", "repo/DE-1", **hooks.TERMINAL)
        self.assertEqual(code, 0, err)
        self.assertEqual(self.accepted(), [])

    def test_after_an_answer_that_left_the_queue(self):
        run = self.stopped()
        self.full = True
        self.tools.statuses[run.agent] = "gone"
        self.engine.answer(run, "Go on")
        self.full = False
        self.other_stop(lambda: resume_answers(self.engine))

    def test_after_a_retry_that_accepts_none(self):
        self.stopped()
        self.other_stop(lambda: self.run_main("retry", "repo/DE-1"))


if __name__ == "__main__":
    unittest.main()
