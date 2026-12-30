"""An older go comes back only where nothing newer can stand over it. features/typed_go.md, "When an older go comes back"."""

import isolation  # noqa: F401
import json
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import test_typed_go as typed  # noqa: E402
from test_typed_go_faults import QUEUED, Prompts, full_disk, no_lock, scheduled  # noqa: E402
from workshop.features import question_guard, typed_go  # noqa: E402

GATE, ITEM = question_guard.file_of("gate", "r/1"), question_guard.file_of("work_item", "r/7")
TOLD = "has ended, as workshop can't tell whether a newer one came after it. Tell the person."
UNLISTED = "Each unused go has ended, as workshop can't read its list"


def used(file):
    return file.replace("goes/", "goes/used-")


def without(key):
    return lambda go: {name: value for name, value in go.items() if name != key}


BROKEN = {
    "half a file": lambda go: "{",
    "an empty object": lambda go: {},
    "a list": lambda go: [go],
    "no time": without("at"),
    "a time that is no number": lambda go: go | {"at": "noon"},
    "no words": without("said"),
    "a place that is no number": lambda go: go | {"nth": "2"},
    "a broken go under it": lambda go: go | {"was": [{"said": "approve #1"}]},
    "no list of those under it": lambda go: go | {"was": "none"},
}


class Order(Prompts):
    def spoil(self, name, how):
        path = self.store.root / name
        said = how(json.loads(path.read_text(encoding="utf-8")))
        path.write_text(said if isinstance(said, str) else json.dumps(said), encoding="utf-8")

    def at_now(self):
        engine = self.engine()
        engine.clock = lambda: self.now
        return engine

    def fresh(self):
        """No go of the case before is left."""
        for path in (*(self.store.root / question_guard.GOES).glob("*.json"), self.store.root / question_guard.ASIDE):
            path.unlink(missing_ok=True)
        self.now += 2 * question_guard.LASTS
        self.gate()
        self.source.held = ["size-l", "risk-high"]

    def late(self, text):
        """The hook on a prompt of a schedule. Gives its line, which is still to come."""
        self.hears(text)
        return scheduled(text) | {"promptId": f"p{self.turn}"}

    def next(self, text):
        self.now += 1
        return self.type(text)

    def under(self, older, no, newer):
        """Two goes of the person with a no of a schedule between them. Gives the line of that no."""
        self.type(older)
        line = self.late(no)
        self.next(newer)
        return line

    def fails(self, act, kind="gate", ref="r/1"):
        """A command on the saved go that fails, with `act` while it is at work. Gives what it prints."""
        engine = self.at_now()
        click = question_guard.saved(engine, kind, ref)
        with mock.patch("sys.stderr") as err, self.assertRaisesRegex(typed.ToolError, "no such move"), question_guard.using(engine, [click]):
            act()
            raise typed.ToolError("no such move")
        return "".join(str(call.args[0]) for call in err.write.call_args_list)

    def approves(self):
        code, _, err = self.run_main("approve", "1")
        return code == 0, err

    def refused(self, said=""):
        done, err = self.approves()
        self.assertFalse(done)
        self.assertIn(said, err)

    def sends_back(self):
        self.assertEqual(self.run_main("send-to", "1", "split it")[0], 0)


class NoProof(Order):
    def test_a_late_line_brings_no_go_back_over_one_that_cannot_be_read(self):
        for what, how in BROKEN.items():
            with self.subTest(what):
                self.fresh()
                line = self.under("approve #1", "wait with #1", "send back #1: split it")
                self.spoil(GATE, how)
                self.write(line)
                self.refused(f"The go for `workshop approve r/1` {TOLD}")

    def test_a_failed_command_puts_no_go_under_one_that_cannot_be_read(self):
        def act(how):
            self.next("send back #1: split it")
            self.spoil(GATE, how)

        for what, how in BROKEN.items():
            with self.subTest(what):
                self.fresh()
                self.type("approve #1")
                self.assertIn(f"The go for `workshop approve r/1` {TOLD}", self.fails(lambda how=how: act(how)))
                self.refused()

    def test_a_late_line_brings_no_go_back_as_the_one_in_use_cannot_be_read(self):
        for what, how in BROKEN.items():
            with self.subTest(what):
                self.fresh()
                line = self.under("queue #7", "wait with #7", "yes queue #7")
                engine = self.at_now()
                with question_guard.using(engine, [question_guard.saved(engine, "work_item", "r/7")]):
                    self.spoil(used(ITEM), how)
                    self.write(line)
                    self.assertIn(TOLD, " ".join(question_guard.settled(engine)))
                self.assertNotEqual(self.queue(), QUEUED)

    def test_a_command_that_stops_before_it_acts_still_says_which_go_ended(self):
        self.under("queue #7", "wait with #7", "yes queue #7")
        engine = self.at_now()
        click = question_guard.saved(engine, "work_item", "r/7")
        self.spoil(ITEM, BROKEN["half a file"])
        with mock.patch("sys.stderr") as err, self.assertRaises(typed.ToolError), question_guard.using(engine, [click]):
            self.fail("it acts")
        self.assertIn(TOLD, "".join(str(call.args[0]) for call in err.write.call_args_list))

    def test_the_go_of_a_failed_command_ends_where_its_file_breaks(self):
        for what, how in BROKEN.items():
            with self.subTest(what):
                self.fresh()
                self.type("approve #1")
                self.assertIn(TOLD, self.fails(lambda how=how: self.spoil(used(GATE), how)))
                self.refused()

    def test_no_go_comes_up_from_under_a_broken_one(self):
        """A schedule sends the newest go. The one under it is the change of mind of the person, and it breaks."""
        self.gate()
        self.type("approve #1")
        self.next("send back #1: split it")
        line = self.late("yes, approve #1")
        self.spoil(GATE, lambda go: go | {"was": [{"said": "send back #1: split it"}, go["was"][1]]})
        self.write(line)
        self.refused("does not count")

    def test_a_broken_go_that_is_deleted_or_replaced_still_ends_the_older_one(self):
        for text in ("stop", "yes, approve #1"):
            with self.subTest(text):
                self.fresh()
                lines = [self.under("approve #1", "wait with #1", "send back #1: split it")]
                self.spoil(GATE, BROKEN["half a file"])
                self.turn += 1
                self.now += 1
                with mock.patch("sys.stderr"):
                    self.assertIn(TOLD, self.quiet(text))
                lines.append(scheduled(text) | {"promptId": f"p{self.turn}"})
                self.write(*lines)
                self.refused()

    def quiet(self, text):
        """heard() on a broken file, which the store reports too."""
        event = {"prompt": text, "session_id": "s", "prompt_id": f"p{self.turn}", "transcript_path": str(self.chat)}
        return " ".join(typed_go.heard(self.at_now(), self.config(), event))

    def config(self):
        return {"repos": {"r": {"path": "/r"}}}

    def test_a_broken_list_ends_each_unused_go(self):
        """A no of the person can be in the part that broke."""
        broken_go = {"transcript": "t", "start": 0, "text": "stop", "at": 1e12, "goes": [{"said": "approve #1"}]}
        forms = {"half a file": lambda nos: "{", "an empty object": lambda nos: {}, "a broken message": lambda nos: nos | {"x": {"at": 1}}, "a broken go": lambda nos: nos | {"x": broken_go}}
        for what, how in forms.items():
            for command in (False, True):
                with self.subTest(what, command=command):
                    self.fresh()
                    if command:
                        self.type("approve #1")

                        def act(how=how):
                            self.type("stop")
                            self.spoil(question_guard.ASIDE, how)

                        self.assertIn(UNLISTED, self.fails(act))
                        self.refused()
                    else:
                        self.type("approve #1")
                        line = self.late("wait with #1")
                        self.spoil(question_guard.ASIDE, how)
                        self.write(line)
                        self.refused(UNLISTED)
                        self.refused()
                    self.type("approve #1")
                    self.assertTrue(self.approves()[0])

    def test_a_broken_go_deleted_without_the_lock_or_a_write_ends_the_older_one(self):
        """The no is about another item, so it ends no go on this one."""
        for what, fails in (("no lock", no_lock), ("a full disk", full_disk)):
            with self.subTest(what):
                self.fresh()
                line = self.under("approve #1", "wait with #1", "send back #1: split it")
                self.spoil(GATE, BROKEN["half a file"])
                self.turn += 1
                with fails(), mock.patch("sys.stderr"):
                    self.assertIn(TOLD, self.quiet("wait with #7"))
                self.write(line)
                self.refused()

    def test_a_no_on_a_broken_go_leaves_the_go_on_another_item(self):
        for what, how in BROKEN.items():
            with self.subTest(what):
                self.fresh()
                self.type("queue #7")
                self.type("approve #1")
                self.spoil(GATE, how)
                self.turn += 1
                with mock.patch("sys.stderr"):
                    self.assertIn("a go that can't be read", self.quiet("stop"))
                self.write(scheduled("stop") | {"promptId": f"p{self.turn}"})
                self.assertEqual(self.queue(), QUEUED)

    def test_the_go_of_a_failed_command_ends_without_the_lock_under_a_newer_one_too(self):
        for newer in (False, True):
            with self.subTest(newer=newer):
                self.fresh()
                self.type("queue #7")
                lock = no_lock()

                def act(newer=newer):
                    if newer:
                        self.write(self.late("yes queue #7"))
                    lock.start()

                try:
                    said = self.fails(act, "work_item", "r/7")
                finally:
                    lock.stop()
                self.assertIn("The go for `workshop queue r/7` has ended, as workshop can't lock its saved goes", said)
                self.assertNotEqual(self.queue(), QUEUED)

    def test_the_tick_sends_a_notice_of_a_go_that_ends(self):
        self.gate()
        line = self.under("approve #1", "wait with #1", "send back #1: split it")
        self.spoil(GATE, BROKEN["half a file"])
        self.write(line)
        engine = self.at_now()
        for _ in range(2):
            typed_go.tick_ended(engine, {})
        [notice] = engine.tools.notify.call_args_list
        self.assertIn("The go for `workshop approve r/1` has ended", notice.args[1])
        self.assertNotIn("Tell the person", notice.args[1])


class ByNumber(Order):
    """The order the person gave them in holds, whatever the clock said."""

    def back_and_on(self, act):
        """The clock is a minute behind for `act`, then right again."""
        self.now -= 60
        act()
        self.now += 120

    def test_the_newer_go_wins_after_a_failed_command(self):
        for how in ("the clock was behind as it came", "the clock is behind after it"):
            with self.subTest(how):
                self.fresh()
                self.type("approve #1")
                if how == "the clock was behind as it came":
                    self.fails(lambda: self.back_and_on(lambda: self.type("send back #1: split it")))
                else:
                    self.now += 100
                    self.fails(lambda: self.back_and_on(lambda: None) if self.next("send back #1: split it") else None)
                self.refused("sends something else")
                self.sends_back()
                self.refused()

    def test_the_clock_is_behind_as_the_older_go_comes_back(self):
        for command in (False, True):
            with self.subTest(command=command):
                self.fresh()
                self.type("approve #1")
                lines = [] if command else [self.late("wait with #1")]

                def act():
                    self.now += 100
                    self.type("send back #1: split it")
                    self.now -= 60

                if command:
                    self.fails(act)
                else:
                    act()
                    self.write(*lines)
                self.refused()
                self.now += 60
                self.refused("sends something else")
                self.sends_back()

    def test_a_late_line_brings_it_back_under_a_newer_go(self):
        for how in ("typed", "click"):
            with self.subTest(how):
                self.fresh()
                self.assertEqual(self.ask(box := self.box()), "")
                self.type("approve #1")
                line = self.late("wait with #1")
                self.back_and_on(lambda: self.type("send back #1: split it") if how == "typed" else self.answer({box[0]: "Send back: split it"}))
                self.write(line)
                self.refused("sends something else")
                self.sends_back()
                self.refused()

    def test_a_go_used_by_a_command_ends_each_one_before_it(self):
        self.type("queue #7")
        line = self.late("wait with #7")
        self.back_and_on(lambda: self.type("yes queue #7"))
        self.assertEqual(self.queue(), QUEUED)
        self.source.held = ["size-l", "risk-high"]
        self.write(line)
        self.assertNotEqual(self.queue(), QUEUED)

    def test_a_go_of_the_person_outlives_a_clock_that_steps_back(self):
        """A schedule sends a go while the clock is behind."""
        self.type("queue #7")
        self.back_and_on(lambda: self.write(self.late("yes queue #7")))
        self.assertEqual(self.queue(), QUEUED)

    def test_two_goes_of_an_older_version_go_by_their_time(self):
        self.gate()
        self.type("approve #1")
        self.spoil(GATE, without("nth"))

        def act():
            self.next("send back #1: split it")
            self.spoil(GATE, without("nth"))

        self.fails(act)
        self.refused("sends something else")
        self.sends_back()


class EachGoOfAnItem(Order):
    def test_a_no_to_the_newer_go_ends_the_older_one_set_aside(self):
        """The no gives the number of the decision, which only the newer go was typed with."""
        self.gate()
        self.type("approve #1")
        line = self.late("wait with #1")
        self.next("send back #1: split it")
        self.spoil(GATE, lambda go: go | {"decision": "43"})
        self.next("no 43")
        self.write(line)
        self.refused()
        self.assertNotEqual(self.run_main("send-to", "1", "split it")[0], 0)


if __name__ == "__main__":
    unittest.main()
