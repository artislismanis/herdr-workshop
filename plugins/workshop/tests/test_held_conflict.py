"""A finished run that is on hold, or that an open question names, keeps its conflict with the PR below for the person: features/hold.md."""

import isolation  # noqa: F401
import os
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from workshop.engine_keeping import Keeping  # noqa: E402
from workshop.features import asks  # noqa: E402
from workshop.pipeline import state_root  # noqa: E402
from workshop.store import Run, Store  # noqa: E402
from workshop.tools import Conflict  # noqa: E402

CARD = "Ask: Keep the layer as it is?\nWhy now: The base moved.\nOption 1: Keep it, and wait.\nOption 2: Move it, and push.\nRecommendation: 1, checked the branch.\nHolds up: r/5\n"


class Keeper(Keeping):
    def __init__(self, store):
        self.store, self.resolved = store, False
        self.tools = mock.MagicMock()
        self.tools.tip.return_value = "new"
        self.tools.tracked_changes.return_value = []
        self.tools.contains.return_value = False
        self.tools.move_onto.side_effect = Conflict("clash")

    def _stop_off_branch(self, run, work):
        pass

    def _overwrites(self, run, work, there):
        pass

    def _root_base(self, run):
        return "main"

    def save(self, run):
        pass

    def _resolve(self, run, onto, moved):
        self.resolved = True


class HeldConflict(unittest.TestCase):
    def setUp(self):
        self.home = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(mock.patch.dict(os.environ, {"HOME": self.home, "XDG_STATE_HOME": str(Path(self.home) / "state")}))
        self.store = Store(state_root())

    def run_of(self, key, **fields):
        run = Run(repo="r", key=key, repo_path=self.home, base="main", pipeline={"name": "x", "steps": []}, stands="finished", worktree=self.home, **fields)
        self.store.save(run)
        return run

    def resolves(self, run):
        keeper = Keeper(self.store)
        keeper.restack(run)
        return keeper.resolved

    def test_a_held_finished_run_waits_for_the_person(self):
        self.run_of("4", branch="below")
        run = self.run_of("5", branch="layer", below="4", below_head="old", hold_reason="a decision is open")
        self.assertFalse(self.resolves(run))

    def test_a_named_finished_run_waits_for_the_person(self):
        self.run_of("4", branch="below")
        run = self.run_of("5", branch="layer", below="4", below_head="old")
        card = Path(self.home) / "card.md"
        card.write_text(CARD, encoding="utf-8")
        asks.add(SimpleNamespace(store=self.store), str(card))
        self.assertFalse(self.resolves(run))


if __name__ == "__main__":
    unittest.main()
