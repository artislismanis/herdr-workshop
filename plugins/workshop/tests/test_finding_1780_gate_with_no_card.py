"""Talk of an item whose gate is settled, or whose card can't be read, never crashes a command. features/typed_go.md, Taking a go back."""

import isolation  # noqa: F401
import unittest
from unittest import mock

import test_decision_number_go as base
from test_typed_go import user
from workshop.features import asks
from workshop.shell import ToolError

NO = "the person said no after it"
TALK = ("#1 is the small one", "#1 is not ready", "#1 send back: do not split it")


class NoCard(base.Decisions):
    def test_the_list_is_repaired_where_an_unused_go_is_for_a_gate_settled_elsewhere(self):
        for stands in ("working", "finished"):
            for text in TALK:
                with self.subTest(stands=stands, text=text):
                    self.forget()
                    self.gate()
                    self.type("approve #1")
                    run = self.store.find("r/1")
                    run.stands = stands
                    self.store.save(run)
                    self.write(user(text))
                    (self.store.root / asks.STATE).write_text('{"rows": [1]}', encoding="utf-8")
                    code, _, err = self.run_main("needs-you")
                    self.assertEqual(code, 0, err)

    def test_a_no_is_the_reason_where_the_card_of_the_gate_cannot_be_read(self):
        for give in ("approve #1", "send back #1: rename it"):
            with self.subTest(give):
                self.forget()
                self.gate()
                said = self.type(give)
                self.write(user("#1 is not ready"))
                with mock.patch.object(asks, "cards", side_effect=ToolError("the card is broken")):
                    code, _, err = self.run_main(*self.line(said))
                self.assertNotEqual(code, 0)
                self.assertIn(NO, err)


if __name__ == "__main__":
    unittest.main()
