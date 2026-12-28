"""An edit after your yes that takes every release step out still leaves the run with the person: features/release_steps.md."""

import isolation  # noqa: F401
import unittest

import test_live_check as live_tests
from workshop import work_item_copy
from workshop.sources import WorkItem
from workshop.store import Run

STEP = "- Refresh the data"
BEFORE = f"Body\n\n## Release steps\n\n{STEP}"


class Removed(unittest.TestCase):
    URL = live_tests.Release.URL
    setUp, land = live_tests.Release.setUp, live_tests.Release.land

    def merged_run(self, edited):
        """Lands a run whose work item listed a step as it began and lists none at the merge."""
        began, store = Run(repo="r", key="7", repo_path=str(self.root), base="main", pipeline={"steps": []}), self.engine.store
        files = store.files(began)
        files.mkdir(parents=True, exist_ok=True)
        (files / "build.md").write_text(f"## Release steps\n\n{STEP}\n", encoding="utf-8")
        work_item_copy.save(store, began, (WorkItem("7", "Title", BEFORE, description=BEFORE), []))
        self.source.guard = lambda key, below="": edited
        self.source.get = lambda key: WorkItem(key, "Title", "Body", description="Body")
        self.land("None")
        return store.load("r", "7")

    def test_an_edit_that_removes_every_step_does_not_end_the_run_as_merged(self):
        self.assertNotEqual(self.merged_run("eve changed it.").how, "merged")

    def test_with_no_such_edit_the_run_ends_as_merged(self):
        self.assertEqual(self.merged_run("").how, "merged")


if __name__ == "__main__":
    unittest.main()
