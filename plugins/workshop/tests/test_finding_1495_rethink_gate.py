import isolation  # noqa: F401
import os
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import test_principal_box as boxes  # noqa: E402
from workshop.engine import Engine  # noqa: E402

PIPELINE = {"name": "delivery", "steps": [{"id": "tasks", "kind": "agent", "prompt": "tasks.md"}, {"id": "approve", "kind": "gate", "report": "tasks"}]}


class RethinkAtAGate(boxes.Box):
    def test_rethink_at_a_plan_gate_needs_a_click(self):
        os.environ["CLAUDECODE"] = "1"
        run = self.stop("1", stands="wait", step=1, reason="Accept the plan?")
        tree = self.store.root / "tree"
        tree.mkdir(parents=True, exist_ok=True)
        run.worktree = run.repo_path = str(tree)
        run.pipeline = PIPELINE
        self.store.save(run)
        self.store.files(run).mkdir(parents=True, exist_ok=True)
        (self.store.files(run) / "tasks.md").write_text("The plan.", encoding="utf-8")
        sent = []

        def send_back(engine, found, note, to, **kwargs):
            sent.append(to)
            return found

        with mock.patch.object(Engine, "_send_back", send_back), mock.patch.object(Engine, "_look_alikes", return_value=None), mock.patch("workshop.tools.Tools.own_commits", return_value=[]):
            code, _, err = self.run_main("rethink", "1", "Split it")
        self.assertEqual((code != 0, sent), (True, []), err)


if __name__ == "__main__":
    unittest.main()
