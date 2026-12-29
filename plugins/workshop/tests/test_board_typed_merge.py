"""The board shows a merge that waits on a typed go as one that merges by itself. features/typed_go.md."""

import isolation  # noqa: F401
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import test_board_left_out as board  # noqa: E402
from workshop.engine_base import MERGING, pr_key  # noqa: E402


class TypedMerge(unittest.TestCase):
    def test_a_typed_go_keeps_a_left_out_work_item_merging_by_itself(self):
        entry = {"no_go": True, "typed": {pr_key(board.PR): {"head": "a1", "cell": "S-high"}}}  # what go_of() saves
        self.assertEqual(board.draw(board.started(size="S", risk="high"), {MERGING: {board.PR: entry}}, cell="S-high"), board.MERGES_ITSELF)


if __name__ == "__main__":
    unittest.main()
