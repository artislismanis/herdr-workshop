"""A merge by the tick names no PR for a clash found at a head that has since moved."""

import isolation  # noqa: F401
import unittest

from test_merge_clash import FAILED, World, url
from workshop.features import merge_clash


class OldHead(World):
    def test_a_pushed_pr_is_not_named_from_the_result_of_its_old_head(self):
        self.pr(1)
        self.pr(2)
        self.clash(1, 2)
        self.tick()
        self.assertEqual(merge_clash.left_by(self.engine, url(1)), [url(2)])
        self.health[url(2)] |= {"head": "fixed", "checks": FAILED}
        self.tick()
        self.assertEqual(merge_clash.left_by(self.engine, url(1)), [])


if __name__ == "__main__":
    unittest.main()
