"""A prompt that no person typed costs the person no go while a command is at work. features/typed_go.md, "Who a no has to come from"."""

import isolation  # noqa: F401
import unittest
from unittest import mock

import test_typed_go as typed

FORMS = ("a schedule", "another session in mid-turn")


class UnsentPromptDuringACommand(typed.Typed):
    def sends(self, text, form):
        """The hook on a prompt that no person typed. Gives the lines that Claude Code writes of it after."""
        self.now += 1
        if form == "a schedule":
            self.turn += 1
            self.heard(text)
            return [typed.in_turn(f"p{self.turn}", typed.user(text, None) | {"isMeta": True, "promptSource": "system", "turnOrigin": "scheduled"})]
        self.write(typed.queue_line("enqueue", text))
        self.heard(text)
        return [typed.queue_line("remove", text), typed.mid_turn(text, {"kind": "peer"})]

    def during(self, act):
        """`workshop queue` on the go of the person, with `act` while it is at work."""
        self.type("queue #7")
        with mock.patch.object(self.source, "move", side_effect=lambda *_: act()):
            return self.queue()

    def queues(self):
        """Whether a go still queues 7. It then makes 7 ready for the next case."""
        done = self.queue() == "Queued r/7."
        self.source.held = ["size-l", "risk-high"]
        return done

    def test_a_go_of_no_person_leaves_the_go_of_a_command_that_fails(self):
        for form in FORMS:
            for late in (False, True):
                with self.subTest(form, late=late):
                    lines = []

                    def act():
                        lines.extend(self.sends("yes queue #7", form))
                        if not late:
                            self.write(*lines)
                        raise typed.ToolError("no such move")

                    self.assertNotEqual(self.during(act), "Queued r/7.")
                    if late:
                        self.write(*lines)
                    self.assertTrue(self.queues())

    def test_a_no_of_no_person_leaves_a_newer_go_as_the_command_before_it_works(self):
        for form in FORMS:
            for no in (False, True):
                with self.subTest(form, no=no):
                    lines = []

                    def act():
                        self.now += 1
                        self.type("yes queue #7")
                        if no:
                            lines.extend(self.sends("wait with #7", form))

                    self.assertEqual(self.during(act), "Queued r/7.")
                    self.source.held = ["size-l", "risk-high"]
                    self.write(*lines)
                    self.assertTrue(self.queues())

    def test_a_no_of_the_person_still_ends_the_go_in_use(self):
        for order in (("no", "go"), ("go", "no")):
            for form in FORMS:
                with self.subTest(form, order=order):
                    def act():
                        for one in order:
                            self.now += 1
                            if one == "no":
                                self.type("stop")
                            else:
                                self.write(*self.sends("yes queue #7", form))
                        raise typed.ToolError("no such move")

                    self.assertNotEqual(self.during(act), "Queued r/7.")
                    self.assertFalse(self.queues())


for name in dir(typed.Typed):
    if name.startswith("test_"):
        setattr(UnsentPromptDuringACommand, name, None)


if __name__ == "__main__":
    unittest.main()
