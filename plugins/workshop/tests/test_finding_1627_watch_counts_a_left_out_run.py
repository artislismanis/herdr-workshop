"""The PR watch counts a left-out run against `max_active`, as each other count does: docs/reference/run-files.md, "A run file that can't be read"."""

import isolation  # noqa: F401
import unittest

from fakes import Case, to_draft
from workshop import tick
from workshop.store import Run


class WatchCountsALeftOutRun(Case):
    def test_the_watch_sees_the_slots_full(self):
        run = Run("repo", "DE-1", str(self.root), "main", to_draft(), pr="https://github.com/o/r/pull/9", stands="finished")
        self.engine.save(run)
        self.engine.store.save(Run("repo", "DE-2", str(self.root), "main", to_draft()))
        self.engine.store.path("repo", "DE-2").write_text("{", encoding="utf-8")
        facts = tick.watch_facts(self.engine, {"max_active": 1, "repos": {"repo": {}}}, run, {"head": "a1", "checks": []})
        self.assertTrue(facts.full)


if __name__ == "__main__":
    unittest.main()
