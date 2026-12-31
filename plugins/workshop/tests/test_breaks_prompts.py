"""What each reviewer is told of the breaks, as sent: features/breaks.md."""

import isolation  # noqa: F401
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from workshop import breaking, profiles  # noqa: E402
from workshop.engine import Engine  # noqa: E402
from workshop.features import breaks  # noqa: E402
from workshop.store import Store  # noqa: E402
from fakes import FakeSource, FakeThrottle, FakeTools  # noqa: E402

TOLD = ("Workshop has broken the changed code one line at a time", "Write no script that breaks the code, and wait for no such run.", "For a line it lists as not tried, judge its tests by reading them.")
FOUND = "## Findings\n\n### F1 blocking: An injection\n\nIn a.py:3.\n\nVERDICT: CHANGES_NEEDED\n"
PASSED = "## Findings\n\nVERDICT: PASS\n"


class Prompts(unittest.TestCase):
    def begin(self, cell, minutes=15):
        limit = mock.patch.object(breaks, "config", lambda: {"repos": {"r": {"break_minutes": minutes}}})
        limit.start()
        self.addCleanup(limit.stop)
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.tools, self.source = FakeTools(self.root), FakeSource()
        self.engine = Engine(self.tools, Store(self.root / "state"), lambda run: self.source, FakeThrottle(), clock=lambda: 1000.0)
        by = {step["id"]: step for step in profiles.build("S-medium", profiles.shipped()["S-medium"])["steps"]}
        self.tools.tree, self.tools.touched_files = "tree0", ["a.py"]
        pipeline = {"name": "x", "steps": [{"id": "build", "kind": "agent", "prompt": "build.md"}, by["ai-review"] | {"panel": ["sonnet", "haiku"]}, by["security"]]}
        self.run = self.engine.start("r", "1", self.root, "main", pipeline, self.source, cell=cell)

    def finish(self, step, text):
        if step == "build":
            self.tools.tree = f"tree{len(self.tools.prompts)}"
        (self.engine.store.files(self.run) / f"{step}.md").write_text(text, encoding="utf-8")
        self.tools.statuses[self.run.step_agent or self.run.agent] = "idle"
        self.run = self.engine.advance(self.run)
        if self.run.breaks.get("state") == "running":
            self.script_ends()

    def script_ends(self):
        records = self.engine.store.records(self.run)
        job = json.loads((records / "breaks-job.json").read_text(encoding="utf-8"))
        (records / "breaks-next.json").write_text(breaking.saved([breaking.Break("a.py", 1, "`f` does nothing", "k", breaking.NOTICED, "")], base=job["base"], tree=job["tree"], finished=True), encoding="utf-8")
        (records / "breaks.exit").write_text("0\n")
        self.run = self.engine.advance(self.run)

    def asked(self):
        """The prompt of each review, two rounds of both, then of each extra reviewer."""
        self.finish("build", "Done\n")
        self.finish("ai-review", FOUND)
        self.finish("security", PASSED)
        self.finish("build", "Done\n")
        self.finish("ai-review", PASSED)
        self.finish("security", PASSED)
        files = self.engine.store.files(self.run)
        sent = {path.name: path.read_text(encoding="utf-8") for step in ("ai-review", "security") for path in files.glob(f"prompt-{step}-*.md")}
        sent |= {f"reviewer {number}": (one["folder"] / "prompt.md").read_text(encoding="utf-8") for number, one in enumerate(self.tools.reviewers)}
        return sent

    def test_every_reviewer_of_a_high_risk_run_is_told_to_read_the_one_report(self):
        self.begin("S-high")
        sent = self.asked()
        self.assertGreaterEqual(len([name for name in sent if name.startswith("prompt-ai-review")]), 2, list(sent))
        self.assertGreaterEqual(len([name for name in sent if name.startswith("prompt-security")]), 2, list(sent))
        self.assertIn("reviewer 0", sent)
        for name, text in sent.items():
            for words in TOLD:
                self.assertIn(words, text, name)
            self.assertIn("breaks.md`", text, name)

    def told_nothing(self):
        sent = self.asked()
        self.assertGreaterEqual(len(sent), 5, list(sent))
        for name, text in sent.items():
            for words in (*TOLD, "breaks.md"):
                self.assertNotIn(words, text, name)

    def test_no_reviewer_of_a_medium_risk_run_is_told_of_it(self):
        self.begin("S-medium")
        self.told_nothing()

    def test_no_reviewer_is_told_of_it_with_the_script_off_even_where_an_earlier_round_left_a_report(self):
        self.begin("S-high", minutes=0)
        (self.engine.store.files(self.run) / "breaks.md").write_text("old\n", encoding="utf-8")
        self.told_nothing()


if __name__ == "__main__":
    unittest.main()
