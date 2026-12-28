import isolation  # noqa: F401
import tempfile
import unittest
from pathlib import Path

from workshop.boardview import doing, waiting
from workshop.store import Run, Store


class ReplyOnTheBoard(unittest.TestCase):
    def test_a_finished_reply_with_nothing_to_send_is_done_and_one_with_a_draft_or_a_finding_needs_you(self):
        for replies, findings, shown in (("[]", "", ("done", [])), ('[{"comment": 12, "reply": "Yes"}]', "", ("check", ["reply-9"])), ("[]", "- blocking: the token is logged", ("check", ["reply-9"]))):
            with self.subTest(replies=replies, findings=findings), tempfile.TemporaryDirectory() as root:
                store = Store(Path(root))
                store.save(Run(repo="r", key="reply-9", repo_path=root, base="main", pipeline={"steps": []}, stands="finished", replying=True, pr="https://github.com/o/r/pull/9", review_findings=findings))
                run = store.load("r", "reply-9")
                (store.files(run) / "replies.json").write_text(replies)
                self.assertEqual((doing(run), [w.ref[1] for w in waiting([run], [], lambda r: False, [], 0.0)]), shown)
