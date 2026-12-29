import isolation  # noqa: F401
import unittest

import test_tick_merge_calls
from test_merge_by_tick import URL
from workshop.engine_base import TICK_MERGE_HELD


class MergedAfterLeft(test_tick_merge_calls.Calls):
    def test_a_merged_pr_that_was_left_for_good_is_not_listed_as_unmerged(self):
        self.pr(draft=False)
        self.tick()
        self.run_.merged_by, self.run_.deployed = "me", "preprod"
        self.engine.save(self.run_)
        self.pr(state="MERGED")
        self.tick()
        self.assertNotIn(URL, self.engine.store.read(TICK_MERGE_HELD))


for name in [name for name in dir(test_tick_merge_calls.Calls) if name.startswith("test_")]:
    setattr(MergedAfterLeft, name, None)  # its tests run in test_tick_merge_calls.py


if __name__ == "__main__":
    unittest.main()
