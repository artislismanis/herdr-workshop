"""A retry accepts no hooks while no stop on the screen warns of them."""

import isolation  # noqa: F401
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import test_retry_hooks_person as hooks  # noqa: E402
from fakes import Case  # noqa: E402


class RetryAfterNote(Case):
    change_hooks, run_main, now_at, accepted, stopped = (getattr(hooks.Stopped, name) for name in ("change_hooks", "run_main", "now_at", "accepted", "stopped"))

    def setUp(self):
        super().setUp()
        (self.root / "config.toml").write_text(f'[repos.repo]\npath = "{self.root}"\n', encoding="utf-8")
        self.full = False
        self.engine.full = lambda: self.full

    def test_a_retry_after_a_note_on_a_queued_run_accepts_no_unseen_hooks(self):
        run = self.stopped()
        self.full = True
        self.tools.statuses[run.agent] = "gone"
        self.engine.answer(run, "Go on")
        code, _, err = self.run_main("note", "repo/DE-1", "Hold on", "--stop", **hooks.TERMINAL)
        self.assertEqual(code, 0, err)
        warned = "adds or changes hooks" in self.now_at().reason
        code, _, err = self.run_main("retry", "repo/DE-1", **hooks.TERMINAL)
        self.assertEqual(code, 0, err)
        if not warned:
            self.assertEqual(self.accepted(), [])


if __name__ == "__main__":
    unittest.main()
