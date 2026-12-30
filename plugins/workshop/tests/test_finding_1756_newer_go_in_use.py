"""A command uses the go it looked at, and never one that took its place since. features/typed_go.md."""

import isolation  # noqa: F401
import unittest
from unittest import mock

import test_typed_go as typed
from workshop.features import question_guard

USING = question_guard.using


class NewerGoInUse(typed.Typed):
    def test_an_approve_at_work_does_not_use_up_a_later_send_back(self):
        self.gate()
        self.type("approve #1")
        self.now += 1
        typed_yet = []

        def using(engine, clicks):
            if not typed_yet:
                typed_yet.append(self.type("send back #1: split it"))
            return USING(engine, clicks)

        with mock.patch.object(question_guard, "using", using):
            self.assertNotEqual(self.run_main("approve", "1")[0], 0)
        self.assertEqual(len(typed_yet), 1)
        self.assertTrue(self.waits())
        self.assertEqual(self.run_main("send-to", "1", "split it")[0], 0)


for name in dir(typed.Typed):
    if name.startswith("test_"):
        setattr(NewerGoInUse, name, None)


if __name__ == "__main__":
    unittest.main()
