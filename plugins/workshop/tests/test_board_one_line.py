"""Each row of the board takes one line, and the whole reason it waits by itself is in its detail."""

import isolation  # noqa: F401
import unittest

from board_acceptance_world import DELIVERY, NOW, TABBED, World, url
from workshop.boardview import columns, only
from workshop.engine_base import VERDICTS

WIDTHS = (57, 80, 120, 160)
REPO = "a-very-long-repository-name-of-the-team-that-owns-it"
TITLE = "Title of a work item that goes on and on past any width of the panel, whatever it is, to the very last lastword"
HOLD = "the person wants to look at the whole of it once more before anything else is done about holdend"
MERGE = "the checks on the base branch have not all passed yet, and nothing merges before they do mergeend"
LANDS = '[operator]\nact = ["merge-finished", "merge"]\n[repos.r.without_me]\nmerge = ["S-low"]\n'


class OneLine(World):
    extra = LANDS

    def setUp(self):
        super().setUp()
        self.add("838", stands="stop", reason="The tests fail.")
        self.add("839", stands="stop", reason="The tests fail.", hold_reason=HOLD)
        self.add("840", stands="stop", reason="x", pr=url(840), opened=True, hold_reason=HOLD)
        for number, pr in ((926, {"state": "draft"}), (927, {"state": "approved", "move": "others"})):
            self.add(str(number), stands="finished", pr=url(number), quiet=0.1, opened=number == 927)
            self.log(str(number), "profiled", 0.1, cell="S-low", size="S", sized_by="label", risk="low", rated_by="label", decided="workshop", floor="")
            self.pr(number, mine=True, title=TITLE, **pr)
        for key in ("838", "839", "840", "926", "927"):
            self.title_of(key, TITLE)
        self.pr(840, mine=True, move="others", state="awaiting review", title=TITLE)
        self.pr(500, mine=False, move="you", state="needs review", title=TITLE, repo=REPO)
        self.judge(MERGE)
        self.store.write("landing.json", {url(927): {"head": "", "ready": "head927"}})

    def title_of(self, key, title):
        (self.store.files(self.store.load("r", key)) / "work-item.md").write_text(f"# {key}: {title}\n", encoding="utf-8")

    def judge(self, why):
        self.store.write(VERDICTS, {"at": self.now, "prs": {url(n): {"kind": "wait", "why": why} for n in (926, 927)}})

    def rows(self, tab, width):
        return [line for line in self.listing(self.board(), tab, width) if line.ref]

    def waiting(self, width, tab=NOW):
        board = self.board()
        lines = self.listing(board, tab, width)
        return {title: self.section(lines, title) for title in ("Needs you", "On hold", "Merging by itself")}

    def test_each_row_on_each_tab_is_one_line_no_wider_than_the_panel(self):
        for width in WIDTHS:
            for name, tab in {**TABBED, "Now": NOW}.items():
                with self.subTest(width=width, tab=name):
                    board = self.board()
                    lines = self.listing(board, tab, width)
                    refs = [line.ref for line in lines if line.ref]
                    self.assertEqual(len(refs), len(set(refs)))
                    for line in lines:
                        if line.ref:
                            self.assertLessEqual(columns(line.text), width, line.text)

    def test_the_title_starts_in_one_column_and_the_reason_comes_after_it(self):
        for width in WIDTHS:
            with self.subTest(width=width):
                found = self.waiting(width)
                self.assertTrue(all(found.values()), found)
                starts = {line.text.index("Title") for lines in found.values() for line in lines}
                self.assertEqual(len(starts), 1, found)
                for line in (line for lines in found.values() for line in lines):
                    self.assertIn("…", line.text)

    def test_a_long_reason_follows_the_title_and_is_cut(self):
        for key in ("839", "840", "926", "927"):
            self.title_of(key, "Fix tax")
        for item in self.prs:
            if item["number"] != 500:
                item["title"] = "Fix tax"
        self.write_snapshot()
        for width in WIDTHS:
            with self.subTest(width=width):
                found = self.waiting(width)
                for title in ("On hold", "Merging by itself"):
                    for line in found[title]:
                        self.assertRegex(line.text, r"Fix tax  the.*…")

    def test_a_long_reason_leaves_each_title_as_it_is_with_a_short_one(self):
        for width in WIDTHS:
            with self.subTest(width=width):
                long = [(line.ref, line.spans[:5]) for line in self.rows(NOW, width)]
                self.judge("x")
                for key in ("839", "840"):
                    self.change(key, hold_reason="x")
                short = [(line.ref, line.spans[:5]) for line in self.rows(NOW, width)]
                self.judge(MERGE)
                for key in ("839", "840"):
                    self.change(key, hold_reason=HOLD)
                self.assertEqual([(ref, [span.text.rstrip() for span in spans]) for ref, spans in long], [(ref, [span.text.rstrip() for span in spans]) for ref, spans in short])

    def test_a_saved_title_shows_some_words_beside_a_long_name(self):
        (row,) = [line for line in self.rows(NOW, 57) if line.ref == ("#pr", url(500))]
        self.assertIn("Title of a", row.text)
        self.assertIn("#500", row.text)

    def test_the_detail_gives_the_whole_reason(self):
        board = self.board()
        for ref, why in ((("r", "839"), HOLD), (("#pr", url(840)), HOLD), (("r", "926"), MERGE), (("#pr", url(927)), MERGE)):
            with self.subTest(ref=ref):
                self.assertIn(ref, [line.ref for line in self.listing(board, NOW, 160)])
                said = " ".join(line.text for line in board.detail(ref, 60))
                self.assertIn(why, " ".join(said.split()))

    def test_the_filter_finds_a_row_by_a_cut_reason_its_title_and_its_key(self):
        lines = self.listing(self.board(), DELIVERY, 57) + self.listing(self.board(), NOW, 57)
        for text, ref in (("holdend", ("r", "839")), ("mergeend", ("r", "926")), ("lastword", ("r", "839")), ("839", ("r", "839"))):
            with self.subTest(text):
                self.assertNotIn(text, "" if text.isdigit() else "".join(line.text for line in lines))
                self.assertIn(ref, [line.ref for line in only(lines, text)])


if __name__ == "__main__":
    unittest.main()
