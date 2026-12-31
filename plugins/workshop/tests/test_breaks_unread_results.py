"""A later round keeps the results of a script that ended before a review read them: features/breaks.md."""

import isolation  # noqa: F401
import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from workshop import breaking  # noqa: E402
from workshop.features import breaks  # noqa: E402
from test_breaks import Breaks  # noqa: E402


class UnreadResults(Breaks):
    def test_a_finished_script_no_review_read_still_counts_for_the_next_round(self):
        run = self.to_review()
        found = [breaking.Break("calc.py", 1, "break k1", "k1", breaking.NOTICED, "")]
        (self.records() / "breaks-next.json").write_text(breaking.saved(found, tree="tree1", finished=True), encoding="utf-8")
        (self.records() / "breaks.exit").write_text("0\n")
        breaks.start(self.engine, run, "tree2", again=True)  # proof sent the run back, and qa starts again
        last = json.loads((self.records() / "breaks-job.json").read_text(encoding="utf-8"))["last"]
        self.assertEqual((breaking.load(Path(last))[0] or {}).get("breaks"), found)


if __name__ == "__main__":
    unittest.main()
