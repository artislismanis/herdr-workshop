"""A stopped row on the board shows the saved title of its work item, at any width."""

import isolation  # noqa: F401
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from board_fakes import joined, pr  # noqa: E402
from test_board_regression import Standing, make  # noqa: E402
from workshop.board import NOW  # noqa: E402
from workshop.boardview import columns, only  # noqa: E402

TITLE = "Show the title of the work item on stopped rows and in notices"
ASK = "Ask: Which tax rate?\nWhy now: It matters.\nOption 1: Ten. Fine.\nRecommendation: 1, as it is fine.\n"
PR = "https://github.com/o/r/pull/1503"


class Titles(Standing):
    def stopped(self, key="1493", title=TITLE, repo="herdr-workshop", **fields):
        run = make(key, "wait", reason=ASK, **fields)
        run.repo = repo
        self.store.save(run)
        if title:
            (self.store.files(run) / "work-item.md").write_text(f"# {key}: {title}\n", encoding="utf-8")
        return run

    def now_lines(self, width):
        self.board.tab, self.board.shown = NOW, True
        return self.board.lines(width)

    def rows(self, width, key="1493"):
        return joined([line for line in self.now_lines(width) if line.ref and line.ref[1].endswith(key)])

    def test_a_stopped_row_shows_its_title_at_every_width(self):
        run = self.stopped(pr=PR)
        self.put(run)
        for width in (57, 80, 120, 160, self.board.list_width(159)):
            with self.subTest(width=width):
                row = self.rows(width)
                self.assertIn(TITLE[:12], row)
                self.assertIn("herdr-workshop/1493 #1503", row)
                self.assertNotIn("Which tax rate?", row)
                self.assertTrue(all(columns(line.text) <= width for line in self.now_lines(width)))

    def test_a_short_title_shows_whole_on_a_narrow_list(self):
        self.put(self.stopped(title="Fix tax", pr=PR))
        self.assertIn("Fix tax", self.rows(57))

    def test_a_row_with_no_saved_title_keeps_the_question(self):
        self.put(self.stopped(title=""))
        row = self.rows(120)
        self.assertIn("herdr-workshop/1493", row)
        self.assertIn("Which tax rate?", row)

    def test_a_folded_helper_shows_the_title_of_the_work_item_after_its_marks(self):
        owner = self.stopped(pr=PR, pipeline={"name": "x", "steps": [{"id": "a", "kind": "agent"}]})
        owner.stands, owner.reason = "finished", ""
        helper = self.stopped("reply-1503", title="", pr=PR, replying=True)
        listed = pr(PR, mine=True, state="changes requested", title="1493 the PR", checks="FAILURE")
        for prs in ((), (listed,)):
            self.put(owner, helper, prs=prs)
            for width in (57, 160):
                with self.subTest(prs=bool(prs), width=width):
                    row = joined(self.now_lines(width))
                    self.assertIn(f"[reply] {TITLE[:12]}", row)

    def test_marks_longer_than_a_line_are_cut_before_the_title_is(self):
        self.put(self.stopped(pr=PR), prs=[pr(PR, mine=True, state="draft", checks="FAILURE", threads=2)])
        row = self.rows(40)
        self.assertIn(TITLE[:12], row)
        self.assertIn("(checks", row)

    def test_a_pr_with_no_run_shows_its_title(self):
        self.put(prs=[pr(PR, title=TITLE)])
        self.assertIn(TITLE[:12], joined(self.now_lines(57)))

    def test_the_filter_keeps_both_lines_of_a_row(self):
        self.put(self.stopped(pr=PR))
        lines = self.now_lines(57)
        for word in ("#1503", "Show the"):
            with self.subTest(word=word):
                self.assertEqual(sum(bool(line.ref) for line in only(lines, word)), 2)

    def test_both_lines_of_the_picked_row_scroll_into_view(self):
        self.put(self.stopped("1", pr=PR), self.stopped("2"))
        lines = self.now_lines(57)
        self.board.picked = ("herdr-workshop", "2")
        last = max(i for i, line in enumerate(lines) if line.ref == self.board.picked)
        self.assertIn(lines[last], self.board.window(lines, 3))
        self.assertEqual(sum(line.ref == self.board.picked for line in self.board.window(lines, 3)), 2)

    def test_the_side_panel_gives_the_reason_before_the_title(self):
        run = self.stopped()
        self.put(run)
        self.board.picked = (run.repo, run.key)
        panel = joined(self.board.detail((run.repo, run.key), 70))
        self.assertLess(panel.index("Which tax rate?"), panel.index("Show the title"))

    def test_the_card_gives_the_reason_before_the_title(self):
        run = self.stopped()
        self.put(run)
        self.board.picked = (run.repo, run.key)
        self.board.engine.choices.return_value = ([("Ten", "reject", "10")], "Say what to do", "reject")
        self.board.press(ord("a"))
        above, found, _ = joined(self.board.note(80)).partition("Which tax rate?")
        self.assertTrue(found)
        self.assertNotIn("Show the title", above)


if __name__ == "__main__":
    unittest.main()
