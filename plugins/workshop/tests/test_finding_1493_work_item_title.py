"""A notice and a stopped row give the title of the work item, not the heading of its PR."""

import isolation  # noqa: F401
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from board_fakes import joined, pr  # noqa: E402
from test_board_regression import Standing, make  # noqa: E402
from workshop import remind  # noqa: E402
from workshop.board import NOW  # noqa: E402

PR = "https://github.com/o/r/pull/1503"
TITLE = "Work item title here"
HEADING = "The PR heading"


class WorkItemTitle(Standing):
    def saved(self, key, stands, title, **fields):
        run = make(key, stands, **fields)
        self.store.save(run)
        (self.store.files(run) / "work-item.md").write_text(f"# {key}: {title}\n", encoding="utf-8")
        return run

    def test_the_notice_of_a_folded_reply(self):
        owner = self.saved("1493", "finished", TITLE, pr=PR, opened=True)
        reply = self.saved("reply-1503", "stop", HEADING, pr=PR, replying=True, reason="It broke.")
        self.store.event(reply, "stop", reason=reply.reason)
        self.put(owner, reply)
        sent = []
        remind.notice(self.store, self.board.standing(), self.now + 3600, lambda title, body: sent.append(title))
        self.assertEqual(sent, [f"r/reply-1503 {TITLE}"])

    def test_a_stopped_row_whose_pr_is_listed(self):
        run = self.saved("1493", "wait", TITLE, pr=PR, reason="Ask: Which tax rate?")
        self.put(run, prs=[pr(PR, mine=True, state="needs review", title=f"1493 {HEADING}")])
        self.board.tab, self.board.shown = NOW, True
        self.assertIn(TITLE, joined(self.board.lines(160)))


if __name__ == "__main__":
    unittest.main()
