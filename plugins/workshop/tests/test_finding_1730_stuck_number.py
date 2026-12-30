"""Where a title or a rating on GitHub is newer than the list, the person gets a way on: a number that works or a form that does. features/typed_go.md."""

import isolation  # noqa: F401
import re
import unittest

import test_decision_number_go as base


class StuckNumber(base.Decisions):
    def way_on(self, act, number, item):
        """Types the number, has the list read again, then types the number it has by then. A reply can also give a form that works."""
        said = self.type(f"{act} {number()}")
        for _ in range(2):
            self.listed()
        if "Run `" in (again := self.type(f"{act} {number()}")):
            return
        named = re.search(rf"`({act} (?:r/{item}|r?#{item}))`", again)
        self.assertTrue(named, f"No number and no form works: {said}\n{again}")
        self.assertIn("Run `", self.type(named[1]))

    def test_a_gate_whose_work_item_has_a_new_title(self):
        self.gate()
        self.source.title = "Drop it all"
        self.way_on("approve", lambda: self.number("1"), "1")

    def test_a_queue_question_whose_rating_or_title_is_new(self):
        for name, title, held in (("rating", "Fix it", ["size-s", "risk-low"]), ("title", "Drop it all", ["size-s", "risk-high"])):
            with self.subTest(name):
                self.source.title = "Fix it"
                self.queued()
                self.source.title, self.source.held = title, held
                self.way_on("queue", lambda: self.of("queue"), "7")
                self.type("no #7")


if __name__ == "__main__":
    unittest.main()
