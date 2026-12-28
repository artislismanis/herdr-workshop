"""A stop that workshop words as yours to clear is yours: features/asks.md, Who settles each one."""

import isolation  # noqa: F401
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from fakes import FakeTools  # noqa: E402
from workshop import owners  # noqa: E402
from workshop.engine import Engine  # noqa: E402
from workshop.engine_base import RESTACK_STEP, route_code  # noqa: E402
from workshop.features import asks  # noqa: E402
from workshop.shell import ToolError  # noqa: E402
from workshop.store import Run, Store  # noqa: E402

STEP = {"id": "build", "kind": "agent", "prompt": "build.md"}
PIPELINE = {"name": "x", "steps": [STEP]}


class OnlyYou(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tools = FakeTools(Path(tmp.name))
        self.engine = Engine(self.tools, Store(Path(tmp.name) / "state"), None, None)

    def owner(self, reason, code):
        run = Run("r", "1", "/x", "main", PIPELINE, pane="p1", stands="stop", step=0, reason=reason, reason_code=code)
        return owners.owner_of(owners.Saved(self.engine, {"repos": {}}, True), asks.Found("run|r/1|", "stop", "?", run=run))[0]

    def test_a_branch_that_could_not_move_is_yours(self):
        reason = f"{RESTACK_STEP['then']['FAILED']['stop']} See restack.md."
        self.assertEqual(self.owner(reason, route_code(RESTACK_STEP, "FAILED")), "person")

    def test_a_dialog_in_a_pane_is_yours(self):
        self.tools.screens["p1"] = "Start fresh | Add to them"
        stop = ToolError("herdr agent failed: agent_blocked")
        run = Run("r", "1", "/x", "main", PIPELINE, pane="p1")
        reason = self.engine._prompt_failed(run, STEP, stop)
        self.assertIn("Press esc in its pane", reason)
        self.assertEqual(self.owner(reason, stop.reason_code), "person")


if __name__ == "__main__":
    unittest.main()
