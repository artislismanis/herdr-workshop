"""A reload reads no whole log for the second check of a ready PR."""

import isolation  # noqa: F401
import unittest
from unittest import mock

from board_fakes import pr  # noqa: E402
from test_board_reads_aside import URL, World  # noqa: E402
from workshop.store import SNAPSHOT  # noqa: E402


class SecondCheck(World):
    cfg = {"repos": {"r": {"second_check": ["high"]}}}

    def test_a_reload_reads_no_whole_log_for_the_second_check(self):
        self.save("5", "finished", pr=URL, opened=True)
        self.store.write(SNAPSHOT, {"prs": {"items": [pr(URL, mine=True, state="ready to merge")]}})
        self.board.reload()
        self.log()
        with mock.patch.object(self.store, "history", wraps=self.store.history) as whole:
            self.board.reload()
        self.assertEqual(whole.call_count, 0)


if __name__ == "__main__":
    unittest.main()
