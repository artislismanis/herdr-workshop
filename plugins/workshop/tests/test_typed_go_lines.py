"""Which line of the transcript goes with which message, with the ids and queue lines that Claude Code writes. features/typed_go.md, "Which line goes with which message"."""

import isolation  # noqa: F401
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import test_typed_go as typed  # noqa: E402
from workshop.store import Store  # noqa: E402

PEER = {"kind": "peer"}
QUEUED = "Queued r/7."
WRITE = Store.write


def scheduled(text):
    return typed.user(text, None) | {"isMeta": True, "promptSource": "system", "turnOrigin": "scheduled"}


def full(store, name, data):
    if name.startswith("agent-settings/"):
        raise OSError(28, "No space left on device")
    return WRITE(store, name, data)


class Lines(typed.Typed):
    def starts(self, text="look at the board", line=typed.user):
        """A message that starts a turn."""
        self.turn += 1
        said = self.heard(text)
        self.write(typed.in_turn(f"p{self.turn}", line(text)))
        return said

    def waits(self, *texts):
        self.write(*(typed.queue_line("enqueue", text) for text in texts))

    def lands(self, text, origin=typed.HUMAN):
        self.write(typed.queue_line("remove", text), typed.mid_turn(text, origin))

    def approves(self):
        return self.run_main("approve", "1")[0] == 0


class ANo(Lines):
    def test_two_messages_of_other_sessions_in_one_turn_leave_the_go_once_both_have_a_line(self):
        self.starts("queue #7")
        self.waits("stop", "stop")
        self.heard("stop")
        self.heard("stop")
        self.lands("stop", PEER)
        self.assertNotEqual(self.queue(), QUEUED)
        self.lands("stop", PEER)
        self.assertEqual(self.queue(), QUEUED)

    def test_a_message_taken_in_whose_line_is_still_to_come_holds_the_go(self):
        self.starts("queue #7")
        self.waits("stop", "stop")
        self.heard("stop")
        self.write(typed.queue_line("remove", "stop"), typed.queue_line("remove", "stop"), typed.mid_turn("stop", PEER))
        self.assertNotEqual(self.queue(), QUEUED)
        self.write(typed.mid_turn("stop"))
        self.assertNotEqual(self.queue(), QUEUED)

    def test_a_message_queued_with_no_words_can_be_any_until_it_is_taken_in(self):
        for text, stays in (("how is CI?", True), ("stop", False)):
            with self.subTest(text):
                self.source.held = ["size-l", "risk-high"]
                self.starts("queue #7")
                self.waits("", "stop")
                self.heard("stop")
                self.lands("stop", PEER)
                self.assertNotEqual(self.queue(), QUEUED)
                self.lands(text)
                self.assertEqual(self.queue() == QUEUED, stays)

    def test_a_message_queued_after_the_hook_ran_holds_nothing(self):
        self.starts("queue #7")
        self.waits("stop")
        self.heard("stop")
        self.lands("stop", PEER)
        self.waits("")
        self.assertEqual(self.queue(), QUEUED)

    def test_messages_that_left_the_queue_hold_nothing(self):
        for leaves in ((typed.queue_line("popAll"),), (typed.queue_line("dequeue"), typed.in_turn("other", typed.user("how is CI?")))):
            with self.subTest(leaves=leaves):
                self.source.held = ["size-l", "risk-high"]
                self.starts("queue #7")
                self.waits("")
                self.turn += 1
                self.heard("stop")
                self.write(*leaves, typed.in_turn(f"p{self.turn}", scheduled("stop")))
                self.assertEqual(self.queue(), QUEUED)

    def test_a_late_line_of_an_unsaved_message_in_mid_turn_clears_no_later_no(self):
        self.starts()
        self.waits("stop")
        with mock.patch.object(Store, "write", full):
            self.heard("stop")
        self.lands("stop", PEER)
        self.starts("queue #7")
        self.waits("stop")
        self.heard("stop")
        self.assertNotEqual(self.queue(), QUEUED)
        self.lands("stop")
        self.assertNotEqual(self.queue(), QUEUED)


class AGo(Lines):
    def test_the_same_words_from_another_sender_leave_the_go_of_the_person(self):
        self.gate()
        self.starts("approve #1")
        self.waits("approve #1")
        self.heard("approve #1")
        self.lands("approve #1", PEER)
        self.starts("approve #1", scheduled)
        self.assertTrue(self.approves())

    def test_a_go_taken_back_in_the_same_turn_proves_no_later_one(self):
        self.gate()
        self.starts()
        texts = "approve #1", "stop", "approve #1"
        self.waits(*texts)
        for text in texts:
            self.heard(text)
        for text, origin in zip(texts, (typed.HUMAN, typed.HUMAN, PEER)):
            self.lands(text, origin)
            self.assertFalse(self.approves())

    def test_a_go_in_mid_turn_counts_once_its_line_is_there(self):
        self.gate()
        self.starts()
        self.waits("approve #1")
        self.assertIn("is saved", self.heard("approve #1"))
        self.assertFalse(self.approves())
        self.lands("approve #1")
        self.assertTrue(self.approves())

    def test_the_line_of_another_turn_proves_nothing(self):
        self.gate()
        self.turn += 1
        self.heard("approve #1")
        self.write(typed.in_turn("other", typed.user("approve #1")))
        self.assertFalse(self.approves())
        self.write(typed.in_turn(f"p{self.turn}", typed.user("approve #1")))
        self.assertTrue(self.approves())


if __name__ == "__main__":
    unittest.main()
