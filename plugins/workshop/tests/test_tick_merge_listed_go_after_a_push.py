"""A listed go given offline, after a push, still answers its run once given again."""

import isolation  # noqa: F401
import json
import unittest

import test_merge_by_tick
from workshop.engine_base import MERGE_HEADS, MERGES
from workshop.merging import merge_listed
from workshop.shell import Offline


class ListedGoAfterAPush(test_merge_by_tick.Lands):
    def test_the_run_that_listed_it_is_answered(self):
        def ready(work, url):
            self.tools.pr.update(isDraft=False)
            self.tools.ci = test_merge_by_tick.GREEN + [{"name": "eval", "state": "IN_PROGRESS", "link": ""}]

        self.tools.mark_ready = ready
        self.tick()
        lister = self.other("DE-8", pr="", stands="wait", independent=True, offered=True, read_head="a2")
        folder = self.engine.store.files(lister)
        folder.mkdir(parents=True, exist_ok=True)
        (folder / MERGES).write_text(f"{test_merge_by_tick.URL}\n", encoding="utf-8")
        (folder / MERGE_HEADS).write_text(json.dumps({test_merge_by_tick.URL: "a2"}), encoding="utf-8")
        self.tools.ci_head, self.tools.parents = "a2", lambda url, sha: ["a1"]
        read, self.engine.person = self.tools.checks, True

        def down(url):
            raise Offline("no network")

        self.tools.checks = down
        with self.assertRaises(Offline):
            merge_listed(self.engine, self.cfg(), lister)
        self.tools.checks, self.tools.ci = read, test_merge_by_tick.GREEN
        self.tools.approve = lambda url, body: None
        merge_listed(self.engine, self.cfg(), lister)
        self.assertFalse((folder / MERGES).exists())


for name in [name for name in dir(test_merge_by_tick.Lands) if name.startswith("test_")]:
    setattr(ListedGoAfterAPush, name, None)  # its tests run in test_merge_by_tick.py


if __name__ == "__main__":
    unittest.main()
