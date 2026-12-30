"""A kept copy of a report never writes over an earlier copy, even where one before it has gone."""

import isolation  # noqa: F401
import tempfile
import unittest
from pathlib import Path

from fakes import Case


class KeepEarlier(Case):
    def test_a_gap_in_the_numbers_loses_no_copy(self):
        folder = Path(tempfile.mkdtemp())
        (folder / "ai-review-2.md").write_text("second", encoding="utf-8")
        (folder / "ai-review.md").write_text("third", encoding="utf-8")
        self.engine._keep_earlier(folder / "ai-review.md")
        self.assertEqual(sorted(path.read_text(encoding="utf-8") for path in folder.iterdir()), ["second", "third"])


if __name__ == "__main__":
    unittest.main()
