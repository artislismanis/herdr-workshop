"""A send-back owed at the cap of the second check still counts where a clash restacks the branch first: features/fresh_read.md."""

import isolation  # noqa: F401
import copy
import unittest

import test_fresh_read_count
import test_second_check


class CountAfterARestack(test_second_check.Checks):
    stopped_at_cap = test_fresh_read_count.SecondCheckAtItsCap.stopped_at_cap

    def test_the_fix_counts_once_the_clash_is_resolved(self):
        run = self.stopped_at_cap()
        below = copy.deepcopy(run)
        below.key, below.stands, below.fresh_read = "DE-0", "finished", {}
        below.branch, below.worktree, below.pr = "DE-0-branch", f"{run.worktree}-below", ""
        self.engine.store.save(below)
        run.below, run.below_head = "DE-0", "0ld0ld0"
        self.engine.save(run)
        self.tools.conflict, self.tools.ancestor = True, False
        run = self.engine.retry(run)
        self.assertEqual(run.current["id"], "restack")
        self.tools.conflict, self.tools.ancestor = False, True
        run.below = ""
        self.engine.save(run)
        run = self.finish_agent(run, run.step_agent, "restack", "VERDICT: DONE\n")
        self.assertEqual((run.current["id"], run.fresh_read["count"]), ("build", 1))


if __name__ == "__main__":
    unittest.main()
