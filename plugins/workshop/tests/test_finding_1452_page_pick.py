import isolation  # noqa: F401
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import test_page  # noqa: E402


class PagePick(test_page.Page):
    def test_the_page_says_which_option_it_recommends(self):
        card = self.config.parent / "card.md"
        card.write_text("Ask: Which table?\nWhy now: Two could hold it.\nOption 1: The old one.\nOption 2: A new one.\nRecommendation: 2, it is apart.\nHolds up: r/1 waits.\n", encoding="utf-8")
        self.run_main("ask", str(card))
        self.run_main("page")
        self.assertIn("A new one", self.part("Needs you"))


if __name__ == "__main__":
    unittest.main()
