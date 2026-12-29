"""A restart of a marked run must not lose the old fault it held back."""

import isolation  # noqa: F401

import test_pre_existing_tests as old
from test_pre_existing import pipeline
from workshop import followups


class HeldBeforeARestart(old.Old):
    def test_a_fault_held_before_a_restart_is_still_drafted_after_the_merge(self):
        self.engine.store.write("follow-ups.json", {"since": "2000-01-01T00:00:00Z"})
        (self.inbox / "old-bug.md").write_text(f"# Old bug\n\nThe export drops rows.\n\n{followups.MARK}0123456789ab\n", encoding="utf-8")
        self.start().raised()
        self.both()
        source = self.engine.source_for(self.run_)
        self.run_ = self.engine.start(self.NAME, "old-bug", self.repo, "main", pipeline(*self.STEPS), source, commands=self.COMMANDS, restart=True)
        self.folder = self.engine.store.files(self.run_)
        self.turn("done")
        self.review()
        self.review()
        self.assertEqual(len(followups.due(self.engine, self.run_, {})), 1)  # what the look after the merge drafts from
