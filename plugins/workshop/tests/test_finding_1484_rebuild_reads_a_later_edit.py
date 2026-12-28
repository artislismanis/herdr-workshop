"""A rebuild reads no text that the guard of the source holds back."""

import isolation  # noqa: F401
import contextlib
import unittest

from fakes import Case
from workshop.engine import Stop
from workshop.sources import WorkItem


class Rebuild(Case):
    def test_a_rebuild_leaves_out_an_edit_made_after_the_yes(self):
        run = self.start()
        self.source.guard = lambda key, below="": "eve changed its description after your yes"
        self.source.get = lambda key: WorkItem(key, "Title", "STRANGER-EDIT")
        run = self.finish_agent(run, "ws-fd420d-de-1", "tasks", "VERDICT: READY\n")
        run.stands = "stop"
        self.engine.save(run)
        with contextlib.suppress(Stop):
            self.engine.retry(self.engine.store.load("repo", "DE-1"), "Plan it again", to="tasks")
        self.assertNotIn("STRANGER-EDIT", (self.kept() / "work-item.md").read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
