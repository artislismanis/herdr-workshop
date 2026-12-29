"""`workshop status` keeps the reason of a waiting merge after `merge-soon` picks the next PR."""

import isolation  # noqa: F401
import unittest

import test_merge_soon
from test_merge_by_tick import RED
from workshop.engine_base import BASES


class Stop(Exception):
    """Ends `merge-soon` after its first turn."""


class ReasonKept(test_merge_soon.Process):
    def test_a_merge_elsewhere_leaves_the_red_base_as_the_reason(self):
        self.waiting_for_the_base()
        self.tip = RED
        self.finish()
        self.tick()
        why = ["unmerged repo/DE-1 main is red: ci failed"]
        self.assertEqual(self.status(), why)
        merge = {"slug": "o/s", "branch": "main", "commit": "m1", "red": [], "at": self.now, "done": True, "repo": "repo", "files": []}
        self.engine.store.write(BASES, {"https://github.com/o/s/pull/1": merge})

        def stop():
            raise Stop

        with self.assertRaises(Stop):
            self.process({self.now: stop})
        self.assertEqual(self.status(), why)


for name in [name for name in vars(test_merge_soon.Process) if name.startswith("test_")]:
    setattr(ReasonKept, name, ReasonKept.__dict__.get(name))


if __name__ == "__main__":
    unittest.main()
