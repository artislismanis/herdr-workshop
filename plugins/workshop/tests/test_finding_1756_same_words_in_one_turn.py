"""A no of the person holds its go where another session sends the same words in the same turn. features/typed_go.md, "Who a no has to come from"."""

import isolation  # noqa: F401
import unittest

import test_typed_go as typed


def queued(what, text):
    return {"type": "queue-operation", "operation": what, "content": text}


class SameWordsInOneTurn(typed.Typed):
    def test_the_line_of_the_other_session_does_not_clear_the_no_of_the_person(self):
        """Claude Code gives each message of a running turn the `prompt_id` of that turn, and writes their lines after all their hooks. Each has its own `enqueue` line."""
        for text in ("stop", "wait with #7"):
            with self.subTest(text):
                self.source.held = ["size-l", "risk-high"]
                self.type("queue #7")
                self.write(typed.user("look at the board"), queued("enqueue", text), queued("enqueue", text))
                self.turn += 1
                self.heard(text)
                self.heard(text)
                self.write(queued("remove", text), typed.mid_turn(text, {"kind": "peer"}))
                self.assertNotEqual(self.queue(), "Queued r/7.")  # the line of the person is still to come
                self.write(queued("remove", text), typed.mid_turn(text))
                self.assertNotEqual(self.queue(), "Queued r/7.")


if __name__ == "__main__":
    unittest.main()
