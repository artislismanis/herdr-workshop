"""An older go never comes back where the file of a newer one can't be read. features/typed_go.md, "Who a no has to come from"."""

import isolation  # noqa: F401
import unittest
from unittest import mock

import test_typed_go as typed
from workshop.features import question_guard


def scheduled(text):
    return typed.user(text, None) | {"isMeta": True, "promptSource": "system", "turnOrigin": "scheduled"}


class OlderGoOverAnUnreadOne(typed.Typed):
    def under(self, older, no, newer):
        """Two goes of the person with the no of a schedule between them. Gives the line of that no, which is still to come."""
        self.type(older)
        self.now += 1
        self.turn += 1
        self.heard(no)
        line = scheduled(no) | {"promptId": f"p{self.turn}"}
        self.now += 1
        self.type(newer)
        return line

    def test_an_approve_stays_ended_where_the_later_send_back_cannot_be_read(self):
        self.gate()
        line = self.under("approve #1", "wait with #1", "send back #1: split it")
        file = self.store.root / question_guard.file_of("gate", "r/1")
        self.assertTrue(file.exists())
        file.write_text("{", encoding="utf-8")
        self.write(line)
        self.assertNotEqual(self.run_main("approve", "1")[0], 0)
        self.assertTrue(self.waits())

    def test_an_older_go_stays_ended_where_the_one_in_use_cannot_be_read(self):
        line = self.under("queue #7", "wait with #7", "yes queue #7")

        def act(*_):
            engine = self.engine()
            engine.clock = lambda: self.now
            used = question_guard.used_of(engine, "work_item", "r/7")
            self.assertTrue(used.exists())
            used.write_text("{", encoding="utf-8")
            self.write(line)
            question_guard.settled(engine)

        with mock.patch.object(self.source, "move", side_effect=act) as moved:
            self.assertEqual(self.queue(), "Queued r/7.")
        self.assertEqual(moved.call_count, 1)
        self.source.held = ["size-l", "risk-high"]
        self.assertNotEqual(self.queue(), "Queued r/7.")


for name in dir(typed.Typed):
    if name.startswith("test_"):
        setattr(OlderGoOverAnUnreadOne, name, None)


if __name__ == "__main__":
    unittest.main()
