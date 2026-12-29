"""Each report with a fault workshop couldn't save is kept, however many there are."""

import isolation  # noqa: F401
import unittest

import test_pre_existing_tests as base
from test_pre_existing import finding


class Unsaved(base.Old):
    VISIBILITY = "PUBLIC"

    def test_a_second_one_leaves_the_first(self):
        self.start("ai-review")
        self.engine.store.state_path("private-faults.json").write_text("{", encoding="utf-8")
        words = ("Security: the first hole", "Security: the second hole")
        for summary in words:
            (self.folder / "ai-review.md").write_text(f"## Findings\n\n{finding(summary=summary)}", encoding="utf-8")
            self.engine._stop_run(self.run_, "ai-review was cut off", "report")
            self.run_.cut_report = "ai-review"
            self.engine.save(self.run_)
            self.run_ = self.engine.retry(self.run_)
            self.assertEqual(self.run_.stands, "working", self.run_.reason)
        kept = "".join(path.read_text(encoding="utf-8") for path in self.folder.rglob("*") if path.is_file())
        self.assertEqual([summary in kept for summary in words], [True, True])


if __name__ == "__main__":
    unittest.main()
