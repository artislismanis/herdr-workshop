"""A no of the person holds its go, also where a prompt that no person typed has the same words. features/typed_go.md, "Who a no has to come from"."""

import isolation  # noqa: F401
import unittest

import test_typed_go as typed


def scheduled(text):
    return typed.user(text, None) | {"isMeta": True, "promptSource": "system", "turnOrigin": "scheduled"}


SENDERS = {
    "a schedule": scheduled,
    "a task notice": lambda text: typed.mid_turn(text, {"kind": "task-notification"}),
    "another session": lambda text: typed.mid_turn(text, {"kind": "peer"}),
}


class SameWordsTwice(typed.Typed):
    def test_the_line_of_the_other_prompt_does_not_clear_the_no_of_the_person(self):
        for who, line in SENDERS.items():
            for text in ("stop", "wait with #7"):
                with self.subTest(who, text=text):
                    self.source.held = ["size-l", "risk-high"]
                    self.type("queue #7")
                    for _ in range(2):  # one is of the other sender and one is of the person
                        self.turn += 1
                        self.heard(text)
                    self.write(line(text))
                    self.assertNotEqual(self.queue(), "Queued r/7.")  # the line of the person is still to come
                    self.write(typed.mid_turn(text))
                    self.assertNotEqual(self.queue(), "Queued r/7.")


if __name__ == "__main__":
    unittest.main()
