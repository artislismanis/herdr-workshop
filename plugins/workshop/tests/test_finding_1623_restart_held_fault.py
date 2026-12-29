"""A restart of a marked run must not lose the old fault it held back."""

import isolation  # noqa: F401

import test_pre_existing_tests as old
from test_pre_existing import pipeline
from workshop import findings, followups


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


class HeldBeforeANewPlan(old.Old):
    STEPS = ("tasks", "build", "qa", "ai-review", "security")

    def built(self):
        """To the first review. The agent of `tasks` is the run's own."""
        self.tools.statuses[self.run_.agent] = "idle"
        return self.turn("VERDICT: READY\n").turn("done")

    def again(self, way):
        """The run plans once more, and its new reviews find nothing."""
        done, claimed = (self.inbox / folder / "old-bug.md" for folder in ("done", "claimed"))
        if not claimed.exists():  # the inbox put it away when the run finished
            done.rename(claimed)
        if way == "restart":
            source = self.engine.source_for(self.run_)
            self.run_ = self.engine.start(self.NAME, "old-bug", self.repo, "main", pipeline(*self.STEPS), source, commands=self.COMMANDS, restart=True)
        else:
            self.run_ = self.engine.send_to(self.run_, "tasks", "Plan it another way")
        self.assertEqual(self.run_.current["id"], "tasks")
        self.built().review().review()

    def test_the_drafting_call_gets_the_words_that_a_new_plan_set_aside(self):
        for way in ("restart", "send-back"):
            with self.subTest(way):
                self.setUp()
                self.engine.store.write("follow-ups.json", {"since": "2000-01-01T00:00:00Z"})
                (self.inbox / "old-bug.md").write_text(f"# Old bug\n\nThe export drops rows.\n\n{followups.MARK}0123456789ab\n", encoding="utf-8")
                source = self.engine.source_for(old.Run(repo=self.NAME, key="old-bug", repo_path=str(self.repo), base="main", pipeline={"steps": []}))
                self.run_ = self.engine.start(self.NAME, "old-bug", self.repo, "main", pipeline(*self.STEPS), source, commands=self.COMMANDS)
                self.folder = self.engine.store.files(self.run_)
                self.built().raised()
                self.both().review()
                self.assertEqual(self.run_.stands, "finished", self.run_.reason)
                self.run_.pr = "https://github.com/acme/repo/pull/1"
                self.again(way)
                self.assertNotIn("The export drops a row.", self.said())
                self.assertEqual(findings.load(self.engine.store.record(self.run_, findings.FILE)), {})
                self.run_.stands, self.run_.left_as, self.run_.merged_by = "finished", "merged", "someone"
                self.engine.store.save(self.run_)
                self.engine.store.event(self.run_, "merged", by="someone", approved=True)
                (call,) = self.tick(self.drafts_of("held:1"))
                self.assertIn("The export drops a row.", call["prompt"])
                self.assertEqual([d["finding"] for d in self.waiting("old-bug")], ["held:1"])
