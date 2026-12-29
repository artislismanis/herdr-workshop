"""A clash names no PR that the last read of the PRs no longer lists."""

import isolation  # noqa: F401
import unittest

from test_merge_clash import World, url
from workshop.backlog import SNAPSHOT
from workshop.features import merge_clash


class ClosedPr(World):
    def test_a_closed_pr_that_left_the_list_is_in_no_clash(self):
        self.pr(1)
        self.pr(2)
        self.clash(1, 2)
        self.tick()
        self.engine.store.write(SNAPSHOT, {"repos": {}, "prs": {"polled_at": 200.0, "error": "", "items": [{"url": url(2), "state": "approved"}]}})
        self.assertEqual(self.current()[0], [])


if __name__ == "__main__":
    unittest.main()
