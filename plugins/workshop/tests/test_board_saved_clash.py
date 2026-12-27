"""A saved clash of two PRs costs a reload no read of the run files that stayed the same."""

import isolation  # noqa: F401
import unittest
from unittest import mock

from board_fakes import pr  # noqa: E402
from test_board_reads_aside import World  # noqa: E402
from workshop.features import merge_clash  # noqa: E402
from workshop.store import SNAPSHOT, run_from  # noqa: E402

ONE, TWO = (f"https://github.com/o/r/pull/{number}" for number in (7, 8))
HEADS = {ONE: "h7", TWO: "h8"}


class SavedClash(World):
    def setUp(self):
        super().setUp()
        self.save("7", "finished", pr=ONE, opened=True)
        self.save("8", "finished", pr=TWO, opened=True)
        self.store.write(SNAPSHOT, {"prs": {"items": [pr(url, mine=True, state="ready to merge") for url in HEADS]}})
        self.store.write(merge_clash.STATE, {"green": HEADS, "untested": {}, "pairs": {f"{ONE} {TWO}": {"heads": HEADS, "files": ["log.md"], "first": ONE, "apart": "", "below": []}}})
        self.board.reload()

    def clashes(self):
        return {one.url: one.clash for one in self.board.decisions if one.url}

    def test_only_the_run_file_that_changed_is_parsed(self):
        for change, parses in ((lambda: self.save("2", "working"), 1), (self.log, 0)):
            with self.subTest(parses=parses):
                change()
                with mock.patch("workshop.store.run_from", wraps=run_from) as parsed:
                    self.assertTrue(self.board.reload())
                self.assertEqual(parsed.call_count, parses)
                said = [f"{ONE} and {TWO} clash in log.md. Merge {ONE} first."]
                self.assertEqual(self.clashes(), {ONE: said, TWO: said})

    def test_a_clash_goes_once_the_run_of_one_pr_is_at_work_again(self):
        self.save("8", "working", pr=TWO, opened=True)
        self.board.reload()
        self.assertEqual(self.clashes()[ONE], [])


if __name__ == "__main__":
    unittest.main()
