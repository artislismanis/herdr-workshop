import isolation  # noqa: F401
import unittest

import test_page


class HoldsUp(unittest.TestCase):
    setUp = test_page.Page.setUp
    board = test_page.Page.board
    run_main = test_page.Page.run_main
    text = test_page.Page.text
    part = test_page.Page.part
    entries = test_page.Page.entries
    card = test_page.Page.card

    def test_a_question_keeps_what_waits_beyond_its_work_item(self):
        self.board({"key": "1", "title": "First"})
        self.card("Every merge into main and r/1 wait.")
        [found] = self.entries()
        self.assertIn("Every merge into main", found)


if __name__ == "__main__":
    unittest.main()
