"""A live check that failed keeps its `release` gate with the person: docs/how-to/deploy.md."""

import isolation  # noqa: F401
import unittest

import test_live_check as live_tests
from workshop.boardview import heading
from workshop.store import Run


class Failed(unittest.TestCase):
    URL = live_tests.Release.URL
    setUp, land, events, inside, one = live_tests.Release.setUp, live_tests.Release.land, live_tests.Release.events, live_tests.Release.inside, live_tests.Release.one

    def test_the_gate_of_a_failed_live_check_is_on_the_list_of_the_person(self):
        self.engine.risk_for = lambda run: "low"
        folder = self.engine.store.files(Run(repo="r", key="7", repo_path=str(self.root), base="main", pipeline={"steps": []}))
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "build.md").write_text(f"## Release steps\n\n{live_tests.LINE}\n", encoding="utf-8")
        store = self.inside(self.land(live_tests.LINE))
        store.save(self.one("2", stands="stop", reason="CI red"))
        live_tests.advance_all(self.engine)
        run = self.engine.store.load("r", "7")
        self.assertEqual((run.current["id"], run.for_principal, heading(run)), ("release", False, "Needs you"))


if __name__ == "__main__":
    unittest.main()
