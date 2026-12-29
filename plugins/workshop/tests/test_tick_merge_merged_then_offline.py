"""A merge of the tick is logged once GitHub can be read again."""

import isolation  # noqa: F401
import unittest

import test_merge_by_tick
from workshop.merging import finish_merges
from workshop.shell import Offline


class MergedThenOffline(test_merge_by_tick.Lands):
    def test_it_is_logged_once_github_answers(self):
        for waited in (False, True):
            with self.subTest(a_saved_merge=waited):
                self.setUp()
                if waited:
                    self.tools.mark_ready = lambda work, url: (self.tools.pr.update(isDraft=False), setattr(self.tools, "ci", test_merge_by_tick.RUNNING))
                    self.tick()
                    self.tools.ci, self.now = test_merge_by_tick.GREEN, self.now + 200
                real, down = self.tools.pr_state, []

                def merge(url, admin, sha):
                    self.tools.pr["state"] = "MERGED"
                    down.append(url)
                    raise Offline("gh couldn't reach GitHub")

                def pr_state(url, fresh=False):
                    if down:
                        raise Offline("gh couldn't reach GitHub")
                    return real(url, fresh=fresh)

                self.tools.merge, self.tools.pr_state = merge, pr_state
                finish_merges(self.engine, self.cfg())
                if not waited:
                    self.tick()
                down.clear()
                for _ in range(2):
                    finish_merges(self.engine, self.cfg())
                    self.tick()
                self.assertEqual((self.tools.notes, [e["pr"] for e in self.kinds("merged_by_tick")]), ([], [test_merge_by_tick.URL]))


for name in [name for name in dir(test_merge_by_tick.Lands) if name.startswith("test_")]:
    setattr(MergedThenOffline, name, None)  # its tests run in test_merge_by_tick.py


if __name__ == "__main__":
    unittest.main()
