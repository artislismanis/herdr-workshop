"""A work item with one decision keeps the row it has: docs/reference/board.md, A row for each decision."""

import isolation  # noqa: F401
import unittest

import test_question_first
from board_acceptance_world import World, url


class OneDecision(World):
    shown, question = test_question_first.Side.shown, test_question_first.Side.question

    def test_a_fix_at_work_keeps_the_row_of_the_pr_and_its_question_hidden(self):
        self.add("1", stands="stop", step=1, reason="The delivery broke.", opened=True, pr=url(7))
        self.add("ci-7", stands="working", fixing=True, pr=url(7))
        self.pr(7, mine=True, state="open")
        board = self.board()
        [row] = [row for row in board.standing().rows if row.group == "Needs you"]
        self.assertEqual(row.ref, ("#pr", url(7)))
        self.assertNotIn(" a answer", self.question(board, row.ref))


if __name__ == "__main__":
    unittest.main()
