"""A prompt that no person typed changes no saved go. A no from the person still ends one. features/typed_go.md, "Who a no has to come from"."""

import isolation  # noqa: F401
import contextlib
import json
import random
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import test_typed_go as typed  # noqa: E402
from workshop.engine_base import MERGING  # noqa: E402
from workshop.features import question_guard, typed_go  # noqa: E402
from workshop.merging import cancel  # noqa: E402
from workshop.shell import ToolError  # noqa: E402

NOTICE, PEER = {"kind": "task-notification"}, {"kind": "peer"}


def scheduled(text):
    return typed.user(text, None) | {"isMeta": True, "promptSource": "system", "turnOrigin": "scheduled"}


NOBODY = {
    "a schedule": scheduled,
    "a task notice": lambda text: typed.user(text, NOTICE),
    "a task notice in mid-turn": lambda text: typed.mid_turn(text, NOTICE),
    "another session": lambda text: typed.user(text, PEER),
    "another session in mid-turn": lambda text: typed.mid_turn(text, PEER),
}
PERSON = {"the person": typed.user, "the person in mid-turn": typed.mid_turn}
UNKNOWN = {
    "no mark": lambda text: typed.user(text, None),
    "a new mark": lambda text: typed.user(text, {"kind": "robot"}),
    "a mark of the wrong type": lambda text: typed.user(text, "peer"),
    "a kind of the wrong type": lambda text: typed.user(text, {"kind": ["peer"]}),
    "half of the marks of a schedule": lambda text: typed.user(text, None) | {"promptSource": "system"},
    "a notice joined to another": lambda text: typed.user(f"{text}\nand more", NOTICE),
    "a notice and the person": lambda text: [typed.user(text, NOTICE), typed.mid_turn(text)],
}


class Prompts(typed.Typed):
    def sends(self, text, line):
        """The hook on a prompt, then what Claude Code writes of it."""
        self.turn += 1
        said = self.heard(text)
        wrote = line(text)
        self.write(*(wrote if isinstance(wrote, list) else [wrote]))
        return said

    def counts(self):
        """Whether the go on 7 queues it, then makes 7 ready for the next case."""
        done = self.queue() == "Queued r/7."
        self.source.held = ["size-l", "risk-high"]
        return done


class AMerge(typed.Merged):
    def sends(self, text, line):
        """The hook on a prompt, then its line. In mid-turn the hook gets the id of the turn at work, and the queue has the prompt first."""
        self.chat.touch()
        wrote, turn = line(text), str(self.chat.stat().st_size)
        before, after = [], [typed.in_turn(turn, wrote)]
        if wrote["type"] == "attachment":
            before, after, turn = [typed.queue_line("enqueue", text)], [typed.queue_line("remove", text), wrote], self.turn
        self.adds(*before)
        said = typed_go.heard(self.engine, self.cfg(None), {"prompt": text, "prompt_id": turn, "transcript_path": str(self.chat)})
        self.adds(*after)
        return "\n".join(said)

    def adds(self, *lines):
        with self.chat.open("a", encoding="utf-8") as chat:
            chat.writelines(json.dumps(line) + "\n" for line in lines)

    def ended(self):
        return [event["how"] for event in self.engine.store.history() if event["type"] == "go_ended"]

    def test_a_scheduled_prompt_that_says_wait_and_names_the_pr_leaves_its_go(self):
        for who, line in NOBODY.items():
            with self.subTest(who):
                self.type()
                self.sends("Look at https://github.com/o/r/pull/9 again. If its checks still run, wait for the next look.", line)
                self.assertNotIn("taken back", self.ended())
                self.go()
                self.landed()

    def test_a_merge_that_no_person_typed_does_not_replace_the_go(self):
        for who, line in NOBODY.items():
            with self.subTest(who):
                self.type()
                self.sends("merge #9", line)
                self.sends("merge #9", line)
                self.go()
                self.landed()
        self.assertEqual(self.ended(), ["used"] * len(NOBODY))

    def test_a_merge_that_no_person_typed_is_still_no_go_of_its_own(self):
        self.sends("merge #9", scheduled)
        self.refuses("doesn't show that a person typed it")

    def test_a_no_of_the_person_ends_the_go_under_one_that_nobody_typed(self):
        self.type()
        self.sends("merge #9", scheduled)
        self.type("don't merge #9")
        self.refuses()
        self.assertEqual(self.ended(), ["taken back"])

    def test_a_command_before_the_line_of_the_no_says_to_try_again(self):
        self.type()
        typed_go.heard(self.engine, self.cfg(None), {"prompt": "wait with #9", "prompt_id": "x", "transcript_path": str(self.chat)})
        self.refuses("doesn't say yet who sent it")
        self.assertEqual(self.ended(), [])
        with self.chat.open("a", encoding="utf-8") as chat:
            chat.write(json.dumps(scheduled("wait with #9")) + "\n")
        self.go()
        self.landed()

    def test_a_cancel_ends_a_go_that_is_set_aside(self):
        self.engine.store.write(MERGING, {typed.URL: {"approved": "a1", "from": "a1", "since": 0.0, "run": ""}})
        self.type()
        self.sends("wait with #9", scheduled)
        with mock.patch.object(question_guard, "who_sent", return_value=(None, False)):
            cancel(self.engine, self.cfg(None), typed.URL)
        self.refuses()
        self.assertEqual(self.ended(), ["taken back"])


    def test_a_cancel_says_that_a_go_it_cannot_delete_can_still_count(self):
        def stuck(path, missing_ok=False):
            if path.parent.name == Path(question_guard.GOES).name:
                raise PermissionError(13, "Permission denied")
            return unlink(path, missing_ok=missing_ok)

        unlink = Path.unlink
        self.engine.store.write(MERGING, {typed.URL: {"approved": "a1", "from": "a1", "since": 0.0, "run": ""}})
        self.type()
        with mock.patch.object(Path, "unlink", stuck):
            self.assertIn("can still count", cancel(self.engine, self.cfg(None), typed.URL))


for name in dir(typed.Merged):  # its own tests run in test_typed_go.py
    if name.startswith("test_"):
        setattr(AMerge, name, None)


class WhoSentIt(Prompts):
    def test_only_a_no_that_no_person_typed_leaves_the_go(self):
        for no in ("wait with #7", "stop", "don't queue r/7"):
            for senders, stays in ((NOBODY, True), (PERSON, False), (UNKNOWN, False)):
                for who, line in senders.items():
                    with self.subTest(no, who=who):
                        self.type("queue #7")
                        before = len(self.ended("taken back"))
                        self.assertIn("Taken back: the go for `workshop queue r/7`", said := self.sends(no, line))
                        self.assertIn(typed_go.UNSURE, said)
                        self.assertEqual(self.counts(), stays)
                        self.counts()
                        self.assertEqual(len(self.ended("taken back")) - before, not stays)

    def test_the_same_holds_for_an_unused_click(self):
        for senders, stays in ((NOBODY, True), (PERSON, False)):
            for who, line in senders.items():
                for text in ("wait with #1", "approve #1"):
                    with self.subTest(who, text=text):
                        self.gate()
                        self.click(self.box(), "Accept it")
                        self.sends(text, line)
                        self.assertEqual(self.run_main("approve", "1")[0] == 0, stays or text == "approve #1")
                        self.sends("stop", typed.user)

    def test_a_no_ends_the_goes_it_names_alone(self):
        self.numbers["o/r", "8"] = typed.OPEN
        self.type("queue #7\nqueue #8")
        self.sends("wait with #8", typed.user)
        self.assertTrue(self.counts())
        self.assertIn("no", self.queue("8"))
        self.assertEqual([event["key"] for event in self.ended("taken back")], ["8"])

    def test_a_go_typed_after_a_no_counts_however_late_its_line_comes(self):
        for who, line in {**NOBODY, **PERSON, "no mark": UNKNOWN["no mark"]}.items():
            with self.subTest(who):
                self.type("queue #7")
                self.turn += 1
                self.heard("wait with #7")
                self.type("queue #7")
                self.assertTrue(self.counts())
                self.write(line("wait with #7"))
                self.assertFalse(self.counts())  # the older go stays gone, as the newer one was used

    def test_a_later_no_of_the_person_holds_a_go_that_an_earlier_one_set_aside(self):
        self.type("queue #7")
        self.turn += 1
        self.heard("wait with #7")
        self.turn += 1
        self.assertIn("Taken back", self.heard("stop"))
        self.write(scheduled("wait with #7"))
        self.assertFalse(self.counts())
        self.write(typed.mid_turn("stop"))
        self.assertFalse(self.counts())
        self.assertEqual(len(self.ended("taken back")), 1)

    def test_a_transcript_that_cannot_tell_ends_the_go(self):
        half = json.dumps(scheduled("wait with #7"))[:-9]
        for what, spoil in (("missing", lambda: self.chat.unlink()), ("cut short", lambda: self.chat.write_text("", encoding="utf-8")), ("half a line", lambda: self.chat.open("a").write(half)), ("half a line in the middle", lambda: self.chat.open("a").write(f"{half}\n{half}}}\n"))):
            with self.subTest(what):
                self.write(typed.user("hello"))
                self.type("queue #7")
                before = len(self.ended("taken back"))
                self.turn += 1
                self.heard("wait with #7")
                spoil()
                self.assertFalse(self.counts())
                self.chat.write_text("", encoding="utf-8")
                self.assertEqual(len(self.ended("taken back")) - before, 1)

    def test_with_no_transcript_as_the_hook_runs_the_go_ends_there(self):
        self.type("queue #7")
        self.assertNotIn(typed_go.UNSURE, self.heard("wait with #7", transcript_path=str(self.tmp / "none.jsonl")))
        self.assertEqual((self.files(), len(self.ended("taken back"))), ([], 1))

    def test_a_no_that_cannot_be_saved_ends_the_go_there(self):
        self.type("queue #7")
        with mock.patch.object(question_guard, "save_aside", side_effect=OSError("disk full")):
            self.assertNotIn(typed_go.UNSURE, self.sends("wait with #7", scheduled))
        self.assertFalse(self.counts())
        self.assertEqual(len(self.ended("taken back")), 1)

    def test_a_go_saved_by_an_older_version_counts_and_can_be_taken_back(self):
        old = {"kind": "work_item", "ref": "r/7", "title": "r/7: Fix it", "rated": "Size: L. Risk: high.", "stop": "", "card": "", "command": "queue", "words": "", "said": "queue #7", "at": self.now, "question": "", "source": "typed", "go": "a" * 24, "text": "queue #7", "transcript": str(self.chat), "start": 0}
        for line, stays in ((None, True), (scheduled, True), (typed.user, False)):
            with self.subTest(stays=stays):
                self.type("queue #7")
                [path] = self.files()
                now = json.loads(path.read_text(encoding="utf-8"))
                self.assertEqual(now.keys(), old.keys() | {"turn", "nth"})
                path.write_text(json.dumps(old | {"title": now["title"], "rated": now["rated"]}), encoding="utf-8")
                if line:
                    self.sends("wait with #7", line)
                self.assertEqual(self.counts(), stays)

    def test_a_hook_that_dies_halfway_leaves_no_go_unless_the_transcript_clears_it(self):
        self.numbers["o/r", "8"] = typed.OPEN
        for step in ("named_by", "end"):
            for line, stays in ((None, False), (typed.user, False), (scheduled, True)):
                with self.subTest(step, stays=stays):
                    self.type("queue #7\nqueue #8")
                    self.turn += 1
                    text = f"wait with #7 and #8{'!' * self.turn}"  # words of its own, as the first no never gets a line
                    with mock.patch.object(typed_go, step, side_effect=KeyboardInterrupt), contextlib.suppress(KeyboardInterrupt):
                        self.heard(text)
                    if line:
                        self.write(line(text))
                    self.assertEqual((self.counts(), self.queue("8") == "Queued r/8."), (stays, stays))
                    self.source.held = ["size-l", "risk-high"]
                    self.type("stop")

    def test_a_no_between_the_look_and_the_act_stops_the_command(self):
        self.type("queue #7")
        engine = self.engine()
        engine.clock = lambda: self.now
        click = question_guard.kept(engine, "work_item", "r/7")
        self.turn += 1
        self.heard("stop")
        with self.assertRaisesRegex(ToolError, "taken back"), question_guard.using(engine, [click]):
            self.fail("it acts")

    def test_a_no_that_nobody_typed_during_a_command_changes_nothing(self):
        for fails in (False, True):
            with self.subTest(fails=fails):
                def moves(*_):
                    self.sends("stop", scheduled)
                    if fails:
                        raise ToolError("no such move")

                self.type("queue #7")
                with mock.patch.object(self.source, "move", side_effect=moves):
                    self.queue()
                self.source.held = ["size-l", "risk-high"]
                self.assertEqual(self.counts(), fails)

    def test_the_tick_logs_a_no_that_nothing_came_after(self):
        self.type("queue #7")
        self.sends("stop", typed.user)
        self.assertEqual(self.ended("taken back"), [])
        engine = self.engine()
        engine.clock = lambda: self.now
        for _ in range(2):
            typed_go.tick_ended(engine, {})
            self.assertEqual(len(self.ended("taken back")), 1)


class AnyOrder(Prompts):
    def test_the_hook_run_twice_leaves_the_same_goes_as_one_run(self):
        rolls = random.Random(1756)
        for _ in range(60):
            text, before = rolls.choice(("stop", "wait with #7", "no #8", "queue #7", "#7 is broken")), rolls.random() < 0.8
            line = rolls.choice([*NOBODY.values(), *PERSON.values(), UNKNOWN["no mark"]])
            found = []
            for runs in (1, 2):
                self.type("stop")
                if before:
                    self.type("queue #7")
                self.turn += 1
                for _ in range(runs):
                    self.heard(text)
                self.write(line(text))
                found.append(self.counts())
            with self.subTest(text, before=before):
                self.assertEqual(found[0], found[1])

    def test_a_no_of_the_person_always_ends_the_goes_before_it_and_no_other_prompt_does(self):
        """Made-up prompts whose lines come late and in any order after the hook. `good` is whether an unused go of the person has no doubt on it, `gone` whether it was ended."""
        rolls = random.Random(17)
        seen = {True: 0, False: 0}
        for case in range(60):
            self.type("stop")
            self.type("queue #7")
            waits, ended, plays = [], False, []
            for at in range(rolls.randint(1, 6)):
                person = rolls.random() < 0.25
                text = f"{rolls.choice(('wait with #7', 'stop', 'please hold it'))}{'!' * rolls.randint(0, 1)}"  # often the same words twice
                self.turn += 1
                self.heard(text)
                waits.append(rolls.choice([*(PERSON if person else NOBODY).values()])(text))
                ended = ended or person
                plays.append((person, text))
                if rolls.random() < 0.5:
                    self.assertFalse(self.counts(), plays)  # a line is still to come
                if rolls.random() < 0.5:
                    self.write(*waits)
                    waits = []
            rolls.shuffle(waits)
            self.write(*waits)
            with self.subTest(case, plays=plays):
                self.assertEqual(self.counts(), not ended)
            seen[ended] += 1
        self.assertGreater(min(seen.values()), 5)


if __name__ == "__main__":
    unittest.main()
