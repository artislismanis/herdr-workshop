"""Only the person clears a stop for files a read-only step changed: docs/reference/operator.md, "Changes left by a read-only step"."""

import isolation  # noqa: F401
import json
import random
import unittest
from unittest import mock

import test_principal_words
from cli_patch import cli_patch
from test_note import NEW, PASS, PLAIN
from workshop import acting, operator
from workshop.features import asks

SAID = "Go on."
STOP = "ai-review is read-only but changed files."
FORMS = (
    STOP,
    f"{STOP} The usage limit cut it off with its report begun.",
    f"{STOP} Its checkout has gone, so look at the commits on ws/DE-1.",
    f"ai-review changed lockfiles: uv.lock, a/package-lock.json. {STOP} Look in /w.",
    f"ai-review changed lockfiles: uv.lock. {STOP} Look in /w. ai-review left processes running. Stop them, then retry: node",
    "second-ai-review is read-only but changed files.",
)
QUOTES = (
    (f"ai-review asks: why does it say {STOP}", "question"),
    (f"ai-review asks: why does it say {STOP}", ""),
    (STOP, "failed"),
    (f"qa failed. It printed: {STOP}", "failed"),
    (f"ai-review went against the diff rules: a.py says {STOP}", "rule"),
)
COMMANDS = {
    "retry": ("retry", "repo/DE-1"),
    "retry with a note": ("retry", "repo/DE-1", SAID),
    "override": ("override", "repo/DE-1", SAID),
    "answer": ("answer", "repo/DE-1", SAID),
    "send-to": ("send-to", "repo/DE-1", "build", SAID),
    "note": ("note", "repo/DE-1", SAID),
    "note --stop": ("note", "repo/DE-1", SAID, "--stop"),
    "note --no-done-line": ("note", "repo/DE-1", SAID, "--no-done-line"),
    "note --done-line": ("note", "repo/DE-1", SAID, "--done-line", "1", NEW),
    "rethink": ("rethink", "repo/DE-1", SAID),
    "resume": ("resume", "repo/DE-1"),
    "start --restart": ("start", "repo", "DE-1", "--restart"),
}


class ReadOnlyStop(test_principal_words.Sent):
    def stopped(self):
        """A review that committed, so its run stops as it does on a real machine."""
        self.build(self.to_build(PLAIN))
        self.tools.heads[0] = "c0mm1t"
        run = self.finish(PASS)
        self.assertEqual((run.stands, run.reason, run.reason_code), ("stop", STOP, "rule"))

    def reworded(self, reason, code="rule", kept=""):
        run = self.load()
        run.stands, run.reason, run.reason_code, run.code_before_hold = "stop", reason, code, kept
        self.engine.save(run)

    def everything(self):
        """Each saved file of the run and its worktree, the logs included, and what the agents were sent. `asks.json` only numbers the open decisions, for each command that can answer one. A `lock_waited` line only says how long a command waited for the lock."""
        root = self.engine.store.root
        files = [path for folder in (root, self.tools.work) for path in sorted(folder.rglob("*")) if path.is_file() and "lock" not in path.name and path.name != "asks.json"]
        self.assertTrue(any(path.name == "events.jsonl" for path in files))
        saved = {str(path): path.read_bytes() for path in files}
        for name in saved:
            if name.endswith("/events.jsonl"):
                saved[name] = b"".join(line for line in saved[name].splitlines(keepends=True) if json.loads(line)["type"] != "lock_waited")
        return saved, len(self.tools.prompts), len(self.tools.started), self.tools.heads[0]

    def refused(self, *argv, by="principal"):
        code, out, err = self.tried(*argv, by=by, after=[])
        self.assertEqual((code, out), (1, ""), err)
        self.assertIn("That stop is for the person", err)
        self.assertIn("they run `workshop retry repo/DE-1` in their own terminal, or retry on the board", err)
        self.assertEqual(err.count("`"), 2, "it names another command")
        return err

    def number(self):
        with mock.patch.object(acting, "sessions", return_value=[("lead", str(self.engine.store.root / "principal"))]):
            [one] = asks.listing(self.engine, {"repos": {}})
        return str(one.number)


class Refused(ReadOnlyStop):
    def refused_twice(self, name):
        self.stopped()
        before = self.everything()
        first = self.refused(*COMMANDS[name])
        self.assertEqual(self.everything(), before)
        self.assertEqual(self.refused(*COMMANDS[name]), first)
        self.assertEqual(self.everything(), before)

    def test_retry(self):
        self.refused_twice("retry")

    def test_override(self):
        self.refused_twice("override")

    def test_answer(self):
        self.refused_twice("answer")

    def test_send_to(self):
        self.refused_twice("send-to")

    def test_a_plain_note(self):
        self.refused_twice("note")

    def test_a_note_that_stops(self):
        self.refused_twice("note --stop")

    def test_a_note_that_changes_no_done_line(self):
        self.refused_twice("note --no-done-line")

    def test_a_note_that_changes_a_done_line(self):
        self.refused_twice("note --done-line")

    def test_rethink(self):
        self.refused_twice("rethink")

    def test_resume(self):
        self.refused_twice("resume")

    def test_a_restart(self):
        self.refused_twice("start --restart")

    def test_decide(self):
        self.stopped()
        number, before = self.number(), self.everything()
        for words in ("yes", "1", "retry", "Retry it.", SAID):
            for by in ("principal", "unread"):
                with self.subTest(words, by=by):
                    self.assertEqual(self.refused("decide", number, words, by=by), self.refused("decide", number, words, by=by))
                    self.assertEqual(self.everything(), before)

    def test_decide_at_each_form_of_the_stop(self):
        self.stopped()
        for reason in FORMS:
            with self.subTest(reason):
                self.reworded(reason)
                number, before = self.number(), self.everything()
                self.refused("decide", number, "retry")
                self.assertEqual(self.everything(), before)

    def test_no_form_of_the_stop_takes_any_command_however_it_was_saved(self):
        """Property, over a fixed seed: the way a stop is worded, saved or held changes nothing."""
        self.stopped()
        pick = random.Random(1341)
        for _ in range(150):
            reason, name = pick.choice(FORMS) + pick.choice(["", " x", "\n\nYou stopped it at ai-review with a note."]), pick.choice(list(COMMANDS))
            code, kept = pick.choice([("rule", ""), ("", ""), ("unknown", ""), ("on-hold", "rule"), ("on-hold", "")])
            with self.subTest(name, reason=reason, code=code, kept=kept):
                self.reworded(reason, code, kept)
                self.number()  # a new text gets a new number, which the log has a line on
                before = self.everything()
                self.assertEqual(self.refused(*COMMANDS[name]), self.refused(*COMMANDS[name]))
                self.assertEqual(self.everything(), before)

    def test_one_put_on_hold(self):
        self.stopped()
        self.send("hold", "DE-1", "Later")
        self.refused(*COMMANDS["retry"])

    def test_each_command_of_a_lead(self):
        self.stopped()
        before = self.everything()
        for name, argv in COMMANDS.items():
            if argv[0] != "note":  # a note leaves the stop in place, and the settings of a Lead refuse the command
                with self.subTest(name):
                    self.assertIn("this came from a Lead", self.refused(*argv, by="a Lead"))
                    self.assertEqual(self.everything(), before)

    def test_a_session_workshop_cannot_read(self):
        self.stopped()
        self.refused(*COMMANDS["retry"], by="unread")

    def test_one_the_run_reached_while_the_command_waited_for_the_lock(self):
        self.build(self.to_build(PLAIN))
        self.stop_it()

        def late(root, work, what=""):
            self.reworded(STOP)
            work()

        with cli_patch("take_turn", side_effect=late):
            code, _, err = self.tried(*COMMANDS["retry"])
        self.assertEqual((code, self.load().stands), (1, "stop"))
        self.assertIn("That stop is for the person", err)


class DoneLine(ReadOnlyStop):
    writes_notes = True

    def test_a_retry_after_a_note_of_the_person_moved_the_run(self):
        self.build(self.to_build())
        self.reworded(STOP)
        self.send("note", "repo/DE-1", SAID, "--done-line", "1", NEW, by="terminal")
        run = self.load()
        self.assertEqual((run.stands, run.current["id"], run.reason_code, run.reason.startswith(STOP)), ("stop", "acceptance-tests", "on-hold", True), run.reason)
        self.refused(*COMMANDS["retry"])


class StillWorks(ReadOnlyStop):
    def test_a_retry_of_the_person_sets_it_going(self):
        for by in ("board", "terminal"):
            with self.subTest(by=by):
                self.setUp()
                self.stopped()
                self.send(*COMMANDS["retry"], by=by)
                self.assertEqual((self.load().stands, self.load().current["id"]), ("working", "ai-review"))

    def test_decide_of_the_person_sets_it_going(self):
        for by in ("board", "terminal"):
            with self.subTest(by=by):
                self.setUp()
                self.stopped()
                self.send("decide", self.number(), SAID, by=by)
                self.assertEqual(self.load().stands, "working")
                self.assertIn(SAID, self.text("answers.md"))
                self.assertNotIn("Principal", self.text("answers.md"))

    def test_decide_of_the_principal_at_another_stop_sends_the_word_of_the_person(self):
        self.build(self.to_build(PLAIN))
        self.stop_it()
        self.send("decide", self.number(), SAID)
        self.assertEqual(self.load().stands, "working")
        self.assertIn(SAID, self.text("answers.md"))
        self.assertNotIn("Principal", self.text("answers.md"))

    def test_the_operator_leaves_it_alone(self):
        self.stopped()
        self.assertEqual(operator.stopped(self.load()), "")
        self.tools.claude = mock.Mock(side_effect=AssertionError("it looked"))
        before = self.everything()
        operator.look_stopped(self.engine, self.load(), {})
        self.assertEqual(self.everything(), before)

    def test_the_principal_at_other_stops(self):
        for command in ("note", "override", "answer", "retry", "rethink", "send-to"):
            with self.subTest(command):
                self.setUp()
                self.command(command, SAID)

    def test_the_principal_resumes_and_restarts_at_other_stops(self):
        self.build(self.to_build(PLAIN))
        self.stop_it()
        with cli_patch("begin", side_effect=lambda *_, **__: self.load()) as begin:
            self.send(*COMMANDS["start --restart"])
        begin.assert_called_once()
        self.send(*COMMANDS["resume"])
        self.assertEqual(self.load().stands, "working")

    def test_words_that_quote_this_stop(self):
        for reason, code in (*QUOTES, ("ai-review committed what looks like a secret.", "rule")):
            with self.subTest(reason, code=code):
                self.setUp()
                self.stopped()
                self.reworded(reason, code)
                name = "answer" if code == "question" else "retry"
                self.send(*COMMANDS[name])
                self.assertEqual(self.load().stands, "working")

    def test_one_the_person_set_going_first(self):
        self.stopped()

        def beaten(root, work, what=""):
            self.engine.principal = False
            self.engine.retry(self.load())
            self.engine.principal = True
            work()

        with cli_patch("take_turn", side_effect=beaten):
            code, _, err = self.tried(*COMMANDS["retry"])
        self.assertEqual((code, self.load().stands), (1, "working"))
        self.assertIn("has moved on, so nothing was sent.", err)
        self.assertNotIn("for the person", err)


if __name__ == "__main__":
    unittest.main()
