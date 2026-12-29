"""Finding F1 of #1489: your go, held by a question after a conflict fix, says why or merges."""

import isolation  # noqa: F401
import unittest

import test_shared_holds as shared
from test_merge_by_tick import URL
from workshop.engine_base import CI_SETTLE, DROPPED, MERGING, VERDICTS
from workshop.merging import finish_merges


class Finding(shared.Holds):
    def test_your_go_held_after_a_conflict_fix_says_why_or_merges(self):
        self.ready()
        self.question()
        self.engine.store.write(MERGING, {URL: {"approved": "a0", "from": "a1", "base": "b1", "branch": "main", "checks": ["ci"], "since": self.now, "rounds": 0, "run": "", "ready": True, "fixing": "conflict-9", "fixed": "a1"}})
        self.engine.person = False
        self.now += CI_SETTLE
        finish_merges(self.engine, self.cfg())
        self.tick()
        read = [*self.status(), str(self.engine.store.read(VERDICTS)), str(self.engine.store.read(DROPPED)), str(self.tools.notes)]
        self.assertTrue(self.merged or "an open decision names it" in " ".join(read), f"the go waits and nothing says why: {read}")


if __name__ == "__main__":
    unittest.main()
