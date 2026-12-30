"""The last word of the person holds where two messages have the same words, a write or the lock fails, or two processes act at once. features/typed_go.md, "Taking a go back"."""

import isolation  # noqa: F401
import fcntl
import os
import sys
import threading
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import test_typed_go as typed  # noqa: E402
from workshop.features import question_guard, typed_go  # noqa: E402
from workshop.store import Store  # noqa: E402

WRITE, UNLINK = Store.write, Path.unlink
QUEUED = "Queued r/7."


def scheduled(text):
    return typed.user(text, None) | {"isMeta": True, "promptSource": "system", "turnOrigin": "scheduled"}


def full(store, name, data):
    if name.startswith("agent-settings/"):
        raise OSError(28, "No space left on device")
    return WRITE(store, name, data)


def full_disk():
    return mock.patch.object(Store, "write", full)


def list_full(store, name, data):
    if name == question_guard.ASIDE:
        raise OSError(28, "No space left on device")
    return WRITE(store, name, data)


def stuck_go(path, missing_ok=False):
    if path.parent.name == Path(question_guard.GOES).name and not path.name.startswith("asked-"):
        raise PermissionError(13, "Permission denied")
    return UNLINK(path, missing_ok=missing_ok)


def no_lock():
    return mock.patch.object(question_guard.fcntl, "flock", side_effect=OSError(37, "No locks available"))


class Prompts(typed.Typed):
    def hears(self, *texts):
        """The hook on each prompt, whose lines come later."""
        said = []
        for text in texts:
            self.turn += 1
            self.now += 1
            said.append(self.heard(text))
        return "\n".join(said)

    def tick(self):
        engine = self.engine()
        engine.clock = lambda: self.now
        typed_go.tick_ended(engine, {})


class SameWords(Prompts):
    def test_a_no_with_the_words_of_two_schedules_leaves_the_go_once_both_have_a_line(self):
        self.type("queue #7")
        self.hears("stop", "stop")
        self.write(scheduled("stop"))
        self.assertNotEqual(self.queue(), QUEUED)
        self.write(scheduled("stop"))
        self.assertEqual(self.queue(), QUEUED)

    def test_a_message_that_ended_no_go_is_still_waited_for(self):
        self.hears("stop")
        self.type("queue #7")
        self.hears("stop")
        self.write(scheduled("stop"))  # of the first
        self.assertNotEqual(self.queue(), QUEUED)
        self.write(typed.user("stop"))
        self.assertNotEqual(self.queue(), QUEUED)

    def test_a_line_that_comes_after_its_no_was_settled_clears_no_later_one(self):
        self.type("queue #7")
        self.hears("stop", "stop")
        self.write(typed.user("stop"))
        self.assertNotEqual(self.queue(), QUEUED)  # both end here, and the line of the schedule is still to come
        self.type("queue #7")
        self.hears("stop")
        self.write(scheduled("stop"))
        self.assertNotEqual(self.queue(), QUEUED)

    def test_a_go_with_the_words_of_a_schedule_keeps_its_place_over_an_older_one(self):
        self.gate()
        self.type("approve #1")
        self.hears("send back #1: split it", "send back #1: split it")
        self.write(typed.in_turn(f"p{self.turn - 1}", scheduled("send back #1: split it")))
        self.assertNotEqual(self.run_main("approve", "1")[0], 0)
        self.write(typed.in_turn(f"p{self.turn}", typed.user("send back #1: split it")))
        self.assertEqual(self.run_main("send-to", "1", "split it")[0], 0)


class Fails(Prompts):
    def test_a_no_ends_its_go_without_the_lock_or_a_write(self):
        for what, fails in (("no lock", no_lock), ("a full disk", full_disk)):
            for no in ("wait with #7", "stop"):
                with self.subTest(what, no=no):
                    self.type("queue #7")
                    with fails():
                        said = self.type(no)
                    self.assertIn("Taken back: the go for `workshop queue r/7`", said)
                    self.assertNotEqual(self.queue(), QUEUED)

    def test_a_no_ends_a_go_that_an_earlier_one_set_aside(self):
        for what, fails in (("no lock", no_lock), ("a full disk", full_disk)):
            with self.subTest(what):
                self.type("queue #7")
                self.hears("wait with #7")
                with fails():
                    said = self.type("please don't queue #7")
                self.assertIn("Taken back: the go for `workshop queue r/7`", said)
                self.write(scheduled("wait with #7"))
                self.assertNotEqual(self.queue(), QUEUED)

    def test_the_reply_says_which_go_can_still_count(self):
        def stuck(path, missing_ok=False):
            if path.name == Path(question_guard.ASIDE).name:
                raise PermissionError(13, "Permission denied")
            return UNLINK(path, missing_ok=missing_ok)

        self.type("queue #7")
        self.hears("wait with #7")
        with full_disk(), mock.patch.object(Path, "unlink", stuck):
            said = self.type("please don't queue #7")
        self.assertIn("can still count", said)
        self.assertNotIn("Taken back", said)
        self.assertNotIn("in use", said)

    def test_not_now_in_the_box_ends_the_go(self):
        for what, fails in (("no lock", no_lock), ("a full disk", full_disk)):
            for waits in (False, True):
                with self.subTest(what, waits=waits):
                    self.gate()
                    self.type("approve #1\nqueue #7")
                    if waits:
                        self.hears("wait with #1 and #7")
                    self.assertEqual(self.ask(box := self.box()), "")
                    with fails():
                        self.assertIn("Nothing was saved", self.answer({box[0]: "Not now"}))
                    if waits:
                        self.write(scheduled("wait with #1 and #7"))
                    self.assertNotEqual(self.run_main("approve", "1")[0], 0)

    def test_an_answer_that_cannot_be_saved_ends_the_one_before_it(self):
        for what, fails in (("no lock", no_lock), ("a full disk", full_disk)):
            for how in ("click", "typed"):
                with self.subTest(what, how=how):
                    self.gate()
                    self.type("approve #1")
                    self.assertEqual(self.ask(box := self.box()), "")
                    with fails():
                        said = self.hook("PostToolUse", **self.call, tool_response={"answers": {box[0]: "Send back: split it"}})[2] if how == "click" else self.type("send back #1: split it")
                    self.assertIn("Nothing was saved for r/1", said)
                    self.assertNotEqual(self.run_main("approve", "1")[0], 0)

    def test_a_command_that_acted_is_done_where_the_list_cannot_be_saved(self):
        self.type("queue #7")
        self.hears("wait with #7")
        self.type("queue #7")
        with full_disk():
            self.assertEqual(self.queue(), QUEUED)
        self.write(scheduled("wait with #7"))
        self.source.held = ["size-l", "risk-high"]
        self.assertNotEqual(self.queue(), QUEUED)
        self.assertEqual(len(self.ended()), 1)


    def test_not_now_says_which_go_can_still_count_and_ends_the_one_set_aside(self):
        self.gate()
        self.type("approve #1")
        self.assertEqual(self.ask(box := self.box()), "")
        self.hears("wait with #1")
        with mock.patch.object(Path, "unlink", stuck_go):
            self.assertIn("The go on r/1 can still count", self.answer({box[0]: "Not now"}))
        self.write(scheduled("wait with #1"))
        self.assertNotEqual(self.run_main("approve", "1")[0], 0)

    def test_a_no_ends_its_go_where_the_transcript_cannot_be_looked_at(self):
        look = Path.is_file

        def refused(path, **how):
            if path == self.chat:
                raise PermissionError(13, "Permission denied")
            return look(path, **how)

        self.type("queue #7")
        with mock.patch.object(Path, "is_file", refused):
            self.assertIn("Taken back: the go for `workshop queue r/7`", self.type("stop"))
        self.assertNotEqual(self.queue(), QUEUED)

    def test_a_go_in_use_does_not_come_back_after_a_no_on_a_full_disk(self):
        def moves(*_):
            with full_disk():
                self.heard("stop")
            raise typed.ToolError("no such move")

        self.type("queue #7")
        self.turn += 1
        with mock.patch.object(self.source, "move", side_effect=moves) as moved:
            self.queue()
        self.assertEqual(moved.call_count, 1)
        self.source.held = ["size-l", "risk-high"]
        self.assertNotEqual(self.queue(), QUEUED)

    def test_a_go_whose_command_failed_ends_where_the_lock_fails_too(self):
        lock = no_lock()

        def moves(*_):
            lock.start()
            raise typed.ToolError("no such move")

        self.type("queue #7")
        with mock.patch.object(self.source, "move", side_effect=moves) as moved:
            try:
                self.queue()
            finally:
                lock.stop()
        self.assertEqual(moved.call_count, 1)
        self.source.held = ["size-l", "risk-high"]
        self.assertNotEqual(self.queue(), QUEUED)

    def test_a_go_is_not_saved_where_its_message_cannot_be_and_the_older_one_ends(self):
        self.gate()
        self.type("approve #1")
        with mock.patch.object(Store, "write", list_full):
            self.assertIn("Nothing was saved for r/1", self.type("send back #1: split it"))
        self.assertNotEqual(self.run_main("send-to", "1", "split it")[0], 0)
        self.assertNotEqual(self.run_main("approve", "1")[0], 0)


class AtOnce(Prompts):
    def held(self):
        """Whether some process has the lock."""
        with (self.store.root / "agent-settings" / "goes.lock").open("a") as lock:
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                return True
        return False

    def test_an_answer_saved_as_an_older_go_comes_back_is_kept(self):
        """The tick is about to write the older go as the answer of the person comes in."""
        for how in ("click", "typed"):
            with self.subTest(how):
                self.gate()
                self.assertEqual(self.ask(box := self.box()), "")
                self.type("approve #1")
                self.hears("wait with #1")
                self.write(scheduled("wait with #1"))
                self.turn += 1
                self.now += 1
                answers = threading.Thread(target=self.answer if how == "click" else self.heard, args=({box[0]: "Send back: split it"} if how == "click" else "send back #1: split it",))
                started = []

                def write(store, name, data):
                    if name == question_guard.file_of("gate", "r/1") and not started:
                        started.append(answers.start())
                        answers.join(1)  # with the lock it ends after this write
                    return WRITE(store, name, data)

                with mock.patch.object(Store, "write", write):
                    self.tick()
                    answers.join()
                self.write(typed.user("send back #1: split it"))
                self.assertEqual(len(started), 1)
                self.assertNotEqual(self.run_main("approve", "1")[0], 0)
                self.assertEqual(self.run_main("send-to", "1", "split it")[0], 0)

    def test_each_change_of_a_saved_go_holds_the_lock(self):
        held, rename = [], os.rename

        def write(store, name, data):
            if name.startswith(f"{question_guard.GOES}/") and "/asked-" not in name:
                held.append(self.held())
            return WRITE(store, name, data)

        def renames(*paths):
            if question_guard.GOES in str(paths[0]):
                held.append(self.held())
            return rename(*paths)

        with mock.patch.object(Store, "write", write), mock.patch.object(question_guard.os, "rename", renames):
            self.gate()
            self.click(self.box(), "Accept it")
            self.type("send back #1: split it")
            with mock.patch.object(self.source, "move", side_effect=typed.ToolError("no such move")):
                self.type("queue #7")
                self.queue()  # it fails, so its go is put back
        self.assertEqual(held, [True] * 5)

    def looks(self):
        """An engine, and the go on 7 that a command has in hand."""
        engine = self.engine()
        engine.clock = lambda: self.now
        return engine, question_guard.saved(engine, "work_item", "r/7")

    def test_a_newer_go_with_the_same_words_or_one_that_cannot_be_read_stops_the_command(self):
        file = self.store.root / question_guard.file_of("work_item", "r/7")
        for what, why in (("newer", "A newer go on r/7"), ("broken", "used already or taken back")):
            with self.subTest(what):
                self.type("queue #7")
                engine, click = self.looks()
                self.now += 1
                if what == "newer":
                    self.type("yes queue #7")
                else:
                    file.write_text("{")
                before = file.read_text()
                with self.assertRaisesRegex(typed.ToolError, why), question_guard.using(engine, [click]):
                    self.fail("it acts")
                self.assertEqual(file.read_text(), before)

    def test_an_older_go_back_under_the_one_in_hand_stops_nothing(self):
        self.type("queue #7")
        self.now += 1
        self.hears("wait with #7")
        self.now += 1
        self.type("yes queue #7")
        engine, click = self.looks()
        self.assertEqual(len(question_guard.versions(click)), 1)
        self.write(scheduled("wait with #7"))
        acted = []
        with question_guard.using(engine, [click]):
            acted.append(True)
        self.assertEqual(acted, [True])

    def test_a_command_leaves_the_newer_go_that_another_one_uses(self):
        for fails in (True, False):
            with self.subTest(fails=fails):
                self.type("queue #7")
                engine, older = self.looks()
                first = question_guard.using(engine, [older])
                first.__enter__()
                self.now += 1
                self.type("yes queue #7")
                engine, newer = self.looks()
                used = question_guard.used_of(engine, "work_item", "r/7")
                with question_guard.using(engine, [newer]):
                    first.__exit__(*(typed.ToolError, typed.ToolError("no such move"), None) if fails else (None, None, None))
                    self.assertEqual(question_guard.saved(engine, "work_item", "r/7"), {})
                    self.assertTrue(used.exists())
                self.assertFalse(used.exists())
                self.assertNotEqual(self.queue(), QUEUED)

    def during(self, act):
        """`workshop queue` on the saved go, with `act` while it is at work. Gives the reply, then makes 7 ready again."""
        with mock.patch.object(self.source, "move", side_effect=lambda *_: act()) as moved:
            said = self.queue()
        self.assertEqual(moved.call_count, 1)
        self.source.held = ["size-l", "risk-high"]
        return said

    def test_a_go_used_from_under_one_of_a_schedule_stays_used(self):
        self.type("queue #7")
        self.hears("yes queue #7")
        self.write(scheduled("yes queue #7"))

        def act():
            self.hears("wait with #7")
            self.write(scheduled("wait with #7"))

        self.assertEqual(self.during(act), QUEUED)
        self.assertNotEqual(self.queue(), QUEUED)

    def test_a_no_in_a_command_that_fails_holds_its_go_under_a_newer_one(self):
        def act():
            self.hears("stop", "yes queue #7")
            raise typed.ToolError("no such move")

        for no, back in ((typed.user, False), (scheduled, True)):
            with self.subTest(back=back):
                self.type("queue #7")
                self.during(act)
                self.write(typed.in_turn(f"p{self.turn - 1}", no("stop")), typed.in_turn(f"p{self.turn}", scheduled("yes queue #7")))
                self.assertEqual(self.queue() == QUEUED, back)

    def test_a_no_of_the_person_ends_the_newer_go_and_the_log_has_it(self):
        def act():
            self.now += 1
            self.type("yes queue #7")
            self.type("stop")

        self.type("queue #7")
        self.assertEqual(self.during(act), QUEUED)
        self.assertNotEqual(self.queue(), QUEUED)
        self.assertEqual([event["words"] for event in self.ended("taken back")], ["yes queue #7"])

    def test_a_go_that_cannot_go_back_under_a_newer_one_ends(self):
        file = self.store.root / question_guard.file_of("work_item", "r/7")
        for what, said in (("a full disk", "has ended, as workshop can't put it back"), ("a newer go that can't be read", "")):
            with self.subTest(what):
                disk = full_disk()

                def act():
                    self.hears("yes queue #7")
                    self.write(scheduled("yes queue #7"))
                    if said:
                        disk.start()
                    else:
                        file.write_text("{")
                    raise typed.ToolError("no such move")

                self.type("queue #7")
                try:
                    reply = self.during(act)
                finally:
                    if said:
                        disk.stop()
                self.assertIn("no such move", reply)
                self.assertIn(said, reply)
                self.assertNotEqual(self.queue(), QUEUED)


if __name__ == "__main__":
    unittest.main()
