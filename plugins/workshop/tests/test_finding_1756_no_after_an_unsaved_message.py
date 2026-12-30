"""A no of the person holds its go, also where workshop couldn't save an earlier message with the same words. features/typed_go.md, "Who a no has to come from"."""

import isolation  # noqa: F401
import unittest
from unittest import mock

import test_typed_go as typed
from workshop.store import Store

WRITE = Store.write


def full(store, name, data):
    if name.startswith("agent-settings/"):
        raise OSError(28, "No space left on device")
    return WRITE(store, name, data)


class NoAfterAnUnsavedMessage(typed.Typed):
    def test_the_late_line_of_the_unsaved_message_does_not_clear_the_no_of_the_person(self):
        """Each line has the `promptId` that its hook had, as Claude Code writes it between turns."""
        for text in ("stop", "wait with #7"):
            with self.subTest(text):
                self.source.held = ["size-l", "risk-high"]
                self.turn += 1
                late = typed.user(text, None) | {"isMeta": True, "promptSource": "system", "turnOrigin": "scheduled", "promptId": f"p{self.turn}"}
                with mock.patch.object(Store, "write", full):
                    self.heard(text)
                self.type("queue #7")
                self.turn += 1
                self.heard(text)
                self.write(late)
                self.assertNotEqual(self.queue(), "Queued r/7.")  # the line of the person is still to come
                self.write(typed.user(text) | {"promptId": f"p{self.turn}"})
                self.assertNotEqual(self.queue(), "Queued r/7.")


if __name__ == "__main__":
    unittest.main()
