"""A pass by hand leaves no word of an old security fault in the report, even where workshop can't read its record or put the files back."""

import isolation  # noqa: F401
import unittest
from unittest import mock

import test_pre_existing_tests as base
from test_pre_existing import finding
from workshop.shell import ToolError

MARK = "zanzibar"


class Passed(base.Old):
    VISIBILITY = "PUBLIC"

    def text(self):
        return f"## Findings\n\n{finding(summary=f'Security: {MARK}')}## Handover\n\n- Look at the {MARK}.\n\nVERDICT: PASS\n"

    def nothing_left(self):
        self.assertEqual((self.run_.current["id"], self.run_.stands), ("security", "working"), self.run_.reason)
        report = self.folder / "ai-review.md"
        self.assertNotIn(MARK, report.read_text(encoding="utf-8") if report.exists() else "")
        self.assertNotIn(MARK, self.engine.handover(self.run_))

    def test_with_a_damaged_record(self):
        self.start("ai-review")
        (self.folder / "checked.json").write_text("{", encoding="utf-8")
        self.turn(self.text())
        self.assertEqual(self.run_.stands, "stop")
        self.run_ = self.engine.accept(self.run_, "fine")
        self.nothing_left()

    def test_with_files_that_do_not_go_back(self):
        self.start("ai-review")
        (self.folder / "ai-review.md").write_text(self.text(), encoding="utf-8")
        self.engine._stop_run(self.run_, "you stopped it", "rule")
        self.engine.save(self.run_)
        with mock.patch.object(self.engine, "_restore_proof", side_effect=ToolError("no tree")):
            self.run_ = self.engine.accept(self.run_, "fine")
        self.nothing_left()


if __name__ == "__main__":
    unittest.main()
