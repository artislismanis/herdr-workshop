import isolation  # noqa: F401
import os
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import test_principal_box as boxes  # noqa: E402

STEPS = [
    {"id": "tasks", "kind": "agent", "prompt": "tasks.md"},
    {"id": "acceptance-tests", "kind": "agent", "prompt": "acceptance-tests.md"},
    {"id": "build", "kind": "agent", "prompt": "build.md"},
    {"id": "ci", "kind": "ci"},
]


class NoteAtAGate(boxes.Box):
    def test_a_changed_done_line_needs_a_click_to_move_a_run_off_its_gate(self):
        os.environ["CLAUDECODE"] = "1"
        self.source.report = lambda key, text: None
        run = self.stop("1", stands="wait", step=1, reason="Push the CI fix?")
        tree = self.store.root / "tree"
        tree.mkdir(parents=True, exist_ok=True)
        run.worktree = run.repo_path = str(tree)
        run.pipeline, run.step = {"name": "delivery", "steps": STEPS}, 3
        self.store.save(run)
        files = self.store.files(run)
        files.mkdir(parents=True, exist_ok=True)
        (files / "tasks.md").write_text("# 1\n\n## Done when\n\n- It works.\n\nVERDICT: READY\n", encoding="utf-8")
        _, _, err = self.run_main("note", "1", "Change it", "--done-line", "1", "It works well.")
        run = self.store.find("r/1")
        self.assertEqual((run.stands, run.step), ("wait", 3), err)


if __name__ == "__main__":
    unittest.main()
