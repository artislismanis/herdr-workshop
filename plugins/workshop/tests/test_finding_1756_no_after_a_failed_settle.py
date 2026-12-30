"""A no of the person ends its go, also where workshop can't save what became of an earlier one. features/typed_go.md, "Taking a go back"."""

import isolation  # noqa: F401
import unittest
from unittest import mock

import test_typed_go as typed
from workshop.store import Store

WRITE = Store.write


def scheduled(text):
    return typed.user(text, None) | {"isMeta": True, "promptSource": "system", "turnOrigin": "scheduled"}


def full(store, name, data):
    if name.startswith("agent-settings/"):
        raise OSError(28, "No space left on device")
    return WRITE(store, name, data)


class NoAfterAFailedSettle(typed.Typed):
    def test_a_full_disk_leaves_no_go_that_the_person_said_no_to(self):
        self.numbers["o/r", "8"] = typed.OPEN
        self.type("queue #7\nqueue #8")
        self.turn += 1
        self.heard("wait with #8")
        self.write(scheduled("wait with #8"))
        with mock.patch.object(Store, "write", full):
            self.type("wait with #7")
        self.assertNotEqual(self.queue(), "Queued r/7.")


if __name__ == "__main__":
    unittest.main()
