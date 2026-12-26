"""Where the record lacks the test as it ends, the stop still says the review made a commit."""

import isolation  # noqa: F401
import unittest

import test_pre_existing_tests as base


class LostRecord(base.Old):
    def test_the_stop_names_the_commit_and_the_file(self):
        self.start().raised()
        self.git("commit", "-q", "--allow-empty", "-m", "its own")
        record = self.folder / "checked.json"
        record.write_text("[]", encoding="utf-8")
        self.ran(1)
        self.assertEqual(self.run_.stands, "stop", self.run_.reason)
        self.assertIn("is read-only but changed files", self.run_.reason)
        self.assertIn(str(record), self.run_.reason)


if __name__ == "__main__":
    unittest.main()
