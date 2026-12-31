"""A machine that sends the same change in another form leaves the go of the person in place. features/typed_go.md, Who can end a go."""

import isolation  # noqa: F401
import unittest

import test_decision_number_go as base
from test_no_after_a_go import SYSTEM
from test_typed_go import user

CARD = "Ask: Which?\nWhy now: Two fit.\nOption 1: Split it\nOption 2: Do not split it\nRecommendation: 1, it fits.\n"
FORMS = ("send back #1: do not split it", "send back r/1: do not split it", "#1 send back: do not split it", "r/1 send back: do not split it")


class SameChange(base.Decisions):
    def machine(self, text):
        self.turn += 1
        self.heard(text)
        self.write(user(text, None) | SYSTEM)

    def test_a_typed_go_counts_after_a_machine_sends_its_change_in_any_form(self):
        for mine in FORMS:
            for theirs in FORMS:
                with self.subTest(mine=mine, theirs=theirs):
                    self.forget()
                    self.plan_asks(CARD)
                    said = self.type(mine)
                    self.machine(theirs)
                    code, _, err = self.run_main(*self.line(said))
                    self.assertEqual(code, 0, err)

    def test_a_click_counts_after_a_machine_sends_its_change_in_any_form(self):
        for theirs in FORMS:
            with self.subTest(theirs):
                self.forget()
                self.plan_asks(CARD)
                self.click(self.told("Settle r/1?", "Go"), "Do not split it")
                self.machine(theirs)
                self.assertEqual(self.counting(), ["r/1"])

    def test_a_no_of_the_person_still_ends_it(self):
        self.plan_asks(CARD)
        said = self.type(FORMS[0])
        self.type("no #1")
        self.machine(FORMS[2])
        self.assertNotEqual(self.run_main(*self.line(said))[0], 0)


if __name__ == "__main__":
    unittest.main()
