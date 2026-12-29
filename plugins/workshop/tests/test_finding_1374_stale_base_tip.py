"""No second merge while GitHub still gives the base tip from before the first one."""

import isolation  # noqa: F401
import contextlib
import io
import unittest

import test_merge_soon
from test_merge_by_tick import GREEN, TOP, URL
from workshop.engine_base import CI_SETTLE
from workshop.features import merge_soon


class StaleTip(test_merge_soon.Soon):
    def test_the_next_pr_waits_after_a_waiting_merge_goes_in(self):
        self.a_draft_each()
        self.other("DE-2", pr=TOP)
        against = self.tools.against_base
        self.tools.against_base = lambda url, head: against(url, head) | {"files": [url], "behind": 1 if url == URL and self.behind else 0}
        self.tools.behind = lambda url, base, head: 1
        self.tick()
        self.update_lands()
        self.tools.checks = lambda url: ("u1", GREEN) if url == URL else ("a1", GREEN)
        self.tip = GREEN  # GitHub goes on giving this after the merge
        self.now += CI_SETTLE
        with contextlib.redirect_stdout(io.StringIO()):
            merge_soon.act(self.engine, self.cfg(), merge_soon.due(self.engine, self.cfg()))
        self.assertEqual(self.merged, [(URL, "u1")])


for name in [name for name in vars(test_merge_soon.Soon) if name.startswith("test_")]:
    setattr(StaleTip, name, StaleTip.__dict__.get(name))


if __name__ == "__main__":
    unittest.main()
