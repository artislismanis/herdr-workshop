"""An open PR of yours past the most one search lists is not over, so a refused merge of it asks again."""

import isolation  # noqa: F401
import unittest

from board_fakes import pr  # noqa: E402
from test_board_reads_aside import World  # noqa: E402
from workshop.store import SNAPSHOT  # noqa: E402

LISTED = 25  # the most one search of your open PRs gives


class PastTheCap(World):
    def test_an_open_pr_past_the_cap_of_the_list_is_not_over(self):
        url = "https://github.com/o/r/pull/7"
        self.save("7", "finished", pr=url, opened=True)
        listed = [pr(f"https://github.com/o/r/pull/{number}", mine=True, state="ready to merge") for number in range(900, 900 + LISTED)]
        self.store.write(SNAPSHOT, {"prs": {"polled_at": 200.0, "error": "", "items": listed}})
        self.board.reload()
        self.assertFalse(self.board.ended(url))


if __name__ == "__main__":
    unittest.main()
