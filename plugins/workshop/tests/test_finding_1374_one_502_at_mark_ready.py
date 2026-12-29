"""One HTTP 502 as the tick marks a PR ready leaves the merge for a later try."""

import isolation  # noqa: F401
import unittest

import test_merge_by_tick
from workshop.shell import ToolError


class One502(test_merge_by_tick.Lands):
    def test_one_502_as_the_tick_marks_a_pr_ready_gives_no_merge_up(self):
        def mark_ready(work, url):
            raise ToolError("gh pr failed: HTTP 502: Bad Gateway")

        self.tools.mark_ready = mark_ready
        self.tick()
        self.assertEqual(self.tools.notes, [])


for name in [name for name in vars(test_merge_by_tick.Lands) if name.startswith("test_")]:
    setattr(One502, name, One502.__dict__.get(name))


if __name__ == "__main__":
    unittest.main()
