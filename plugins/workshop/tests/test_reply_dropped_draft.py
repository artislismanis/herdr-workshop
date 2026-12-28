import isolation  # noqa: F401

import test_late_findings as late
from workshop.engine_base import PR_BODY

OLD_TEXT, NEW_TEXT = "The old words", "The new words"


class Dropped(late.Late):
    def test_a_reply_dropped_after_the_run_ended_leaves_the_draft_for_your_go(self):
        self.tools.body = OLD_TEXT
        folder = self.engine.store.files(self.other("reply-9"))
        (folder / PR_BODY).write_text(NEW_TEXT)
        self.ends(answers=None, found="", replies='[{"comment": 12, "reply": "Fixed"}]', passes=lambda run: setattr(run, "body_begun", OLD_TEXT) or run)
        (folder / "replies.json").write_text("[]")
        self.look()
        self.assertEqual((getattr(self.tools, "pr_bodies", []), self.engine.store.load("repo", "reply-9").with_you), ([], True))
