"""An `override` or `send-to` that takes a run past its last build step closes the older notes its sender may close: features/note.md."""

import isolation  # noqa: F401
import contextlib
import io
import json
import os
import random
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from test_early_pr import BLOCKS as EARLY_BLOCKS, RUNNING, Early  # noqa: E402
from test_note import BLOCKS, PASS, PLAIN, SAID  # noqa: E402
from test_principal_words import Sent  # noqa: E402
from workshop import __main__ as cli  # noqa: E402
from workshop.board import Board  # noqa: E402
from workshop.features import note  # noqa: E402
from workshop.pipeline import expand, validate  # noqa: E402

TEXT = [*PLAIN, "pr-text"]
REVIEWS = [*PLAIN, "security", "pr-text"]
OWN = "Keep the cache."


class Closed(Sent):
    def to_review(self, steps=TEXT):
        self.build(self.to_build(steps))
        self.assertEqual(self.at(), ("working", "ai-review"))

    def order(self, *argv, by="terminal"):
        code, out, err = self.tried(*argv, by=by)
        self.assertEqual(code, 0, err)
        return out

    def override(self, by="terminal"):
        self.stop_it()
        return self.order("override", "DE-1", by=by)

    def send_on(self, step="pr-text", by="terminal"):
        self.stop_it()
        return self.order("send-to", "DE-1", step, by=by)

    def events(self, kind="notes_closed"):
        return [e for e in self.engine.store.history() if e["type"] == kind]

    def read(self):
        return [one["read"] for one in self.load().guidance]


class ForwardOrder(Closed):
    def test_send_to_pr_text_leaves_the_run_there(self):
        self.to_review(REVIEWS)
        self.leave()
        self.send_on()
        self.assertEqual((self.at(), self.read()), (("working", "pr-text"), [True]))
        [run] = json.loads(self.order("status", "--json"))["runs"]
        self.assertFalse(run["unread_note"])

    def test_an_override_past_the_last_build_step_stays_there_and_a_restart_drops_the_note(self):
        self.to_review()
        self.leave()
        self.override()
        self.assertEqual((self.at(), self.read()), (("working", "pr-text"), [True]))
        self.engine.start("repo", "DE-1", self.root, "main", self.load().pipeline, self.source, restart=True)
        self.assertEqual(self.load().guidance, [])

    def test_a_note_at_tasks_reaches_the_builder_when_that_step_is_passed(self):
        self.engine.start("repo", "DE-1", self.root, "main", validate(expand({"steps": PLAIN}, "x")), self.source)
        self.leave()
        self.override()
        self.assertEqual((self.at(), self.prompt("build").count(SAID), self.events()), (("working", "build"), 1, []))

    def test_reviews_hold_a_closed_note_and_one_left_after_the_order_still_sends_the_run_back(self):
        self.to_review([*PLAIN, "security"])
        self.leave()
        self.override()
        self.assertEqual((self.read(), self.prompt("security").count(SAID)), ([True], 1))
        self.leave(text=OWN)
        self.finish(PASS)
        prompt = self.prompt("build")
        self.assertEqual((self.at(), self.load().rounds, prompt.count(OWN), prompt.count(SAID)), (("working", "build"), 1, 1, 0))

    def test_held_findings_end_at_build_with_every_note(self):
        self.to_review(REVIEWS)
        self.finish(BLOCKS)
        self.leave()
        self.leave(text=OWN)
        out = self.override()
        prompt = self.prompt("build")
        self.assertEqual((self.at(), prompt.count(SAID), prompt.count(OWN), self.events()), (("working", "build"), 1, 1, []))
        self.assertIn("ai-review.md", prompt)
        self.assertNotIn(SAID, out)

    def test_an_order_that_stops_before_a_pass_closes_none(self):
        self.to_build(TEXT)
        self.stop_it()
        self.leave()
        self.tools.secrets = ["app.py:3"]
        self.order("override", "DE-1")
        self.assertEqual((self.at(), self.read(), self.events()), (("stop", "build"), [False], []))

    def test_a_pass_at_a_budget_stop_closes_none(self):
        self.to_review(REVIEWS)
        self.leave()
        self.engine.budget_for = lambda run: 0.1  # the steps so far cost more than twice this
        run = self.finish(PASS)
        self.assertEqual((self.at(), run.over_budget), (("wait", "ai-review"), True))
        self.engine.accept(run)
        self.assertEqual(self.at(), ("working", "security"))
        self.assertEqual((self.read(), self.events()), ([False], []))

    def test_a_pass_of_a_step_that_failed_past_the_budget_closes_the_note(self):
        self.to_review()
        self.leave()
        self.engine.budget_for = lambda run: 0.1
        self.finish("No verdict.\n")  # workshop asks once more, then stops the run
        run = self.finish("No verdict.\n")
        self.assertEqual((self.at(), run.over_budget), (("stop", "ai-review"), True))
        self.order("override", "DE-1")
        self.assertEqual((self.at(), self.read()), (("working", "pr-text"), [True]))


class Output(Closed):
    def typed(self, *argv):
        """A command from the terminal of a person, through `main`."""
        self.stop_it()
        out = io.StringIO()
        with mock.patch.dict(os.environ), mock.patch("sys.stdin", mock.Mock(isatty=lambda: True)), contextlib.redirect_stdout(out):
            del os.environ["CLAUDECODE"]
            self.assertEqual(cli.main(list(argv)), 0)
        return out.getvalue()

    def test_both_commands_print_each_closed_note_whole(self):
        text = 'Use the "old" parser.\n\n- Keep it.'
        for command in (("override", "DE-1"), ("send-to", "DE-1", "pr-text")):
            with self.subTest(command[0]):
                self.setUp()
                self.to_review()
                self.leave(text=text)
                out = self.typed(*command)
                self.assertIn(text, out)
                self.assertIn("workshop note repo/DE-1", out)

    def test_an_order_that_closes_none_says_nothing_of_notes(self):
        for command in (self.override, self.send_on):
            with self.subTest(command.__name__):
                self.setUp()
                self.to_review()
                self.assertNotRegex(command(), r"(?i)\bnotes?\b")
                self.assertEqual(self.events(), [])

    def test_one_order_logs_one_event_with_no_text(self):
        for by, saved in (("terminal", "person"), ("principal", "principal")):
            with self.subTest(by=by):
                self.setUp()
                self.to_review(REVIEWS)
                self.order("note", "DE-1", SAID, "--no-done-line", by=by)
                self.order("note", "DE-1", OWN, "--no-done-line", by=by)
                self.send_on(by=by)
                [event] = self.events()
                self.assertEqual((len(self.events("overridden")), event["count"], event["by"]), (2, 2, saved))
                self.assertNotIn(SAID, json.dumps(event))


class OnTheBoard(Closed):
    def sent(self, *argv):
        """The command as the board sends it, on the thread it uses for that."""
        self.stop_it()
        board = Board(self.engine, {"repos": {"repo": {}}}, clock=lambda: self.now)
        self.tools.workshop = lambda *args: self.order(*args, by="board")
        board.pending, board.refreshing = [argv], True
        with mock.patch.object(board, "catch_up"):
            board.work_through()
        self.assertEqual(board.pending, [])
        return board

    def drawn(self, board, width=100):
        return "\n".join(line.text for line in board.note(width))

    def test_an_order_from_the_board_says_each_closed_note_until_a_key(self):
        for command in (("override", "repo/DE-1"), ("send-to", "repo/DE-1", "pr-text")):
            with self.subTest(command[0]):
                self.setUp()
                self.to_review()
                self.leave(text="Use the old parser.\n\nIt is quick.")
                self.leave(text=OWN)
                board = self.sent(*command)
                self.now += 3600
                self.assertRegex(self.drawn(board), r"(?s)Use the old parser\.\s+It is quick\..*Keep the cache\..*`answers\.md`")
                self.assertIn('`workshop note repo/DE-1 "<text>"`', self.drawn(board).splitlines())
                self.assertNotIn("Cost (", board.message)
                board.press(ord("w"))
                self.assertEqual(board.message, "")

    def test_the_next_status_line_keeps_the_closed_note_on_screen(self):
        self.to_review()
        self.leave()
        board = self.sent("override", "repo/DE-1")
        board.follow = {"repo/DE-1": None}
        board.carry_on()
        self.assertIn(SAID, self.drawn(board))

    def test_an_order_that_closes_none_says_nothing_on_the_board(self):
        self.to_review()
        board = self.sent("override", "repo/DE-1")
        self.assertEqual((board.message, board.failed), ("", False))


class WhoCloses(Closed):
    def test_the_principal_closes_its_own_and_the_person_note_sends_the_run_back(self):
        self.to_review()
        self.leave()
        self.order("note", "DE-1", OWN, "--no-done-line", by="principal")
        out = self.override(by="principal")
        prompt = self.prompt("build")
        self.assertEqual((self.at(), prompt.count(SAID), prompt.count(OWN)), (("working", "build"), 1, 0))
        self.assertIn(OWN, out)
        self.assertNotIn(SAID, out)

    def test_the_person_closes_any_note(self):
        self.to_review()
        run = self.load()
        run.guidance = [{"text": f"By {by}.", "read": False, "planned": False, "by": by} for by in ("", note.CHAT, note.PICK, note.TAKEN)]
        self.engine.save(run)
        self.override()
        self.assertEqual((self.at(), self.read()), (("working", "pr-text"), [True] * 4))

    def test_a_note_saved_with_no_sender_is_the_persons(self):
        for by, closed in (("principal", False), ("terminal", True)):
            with self.subTest(by=by):
                self.setUp()
                self.to_review()
                run = self.load()
                run.guidance = [{"text": SAID, "read": False, "planned": False}]
                self.engine.save(run)
                self.override(by=by)
                self.assertEqual(len(self.events()), closed)

    def test_no_order_of_the_principal_closes_a_note_of_the_person(self):
        pick = random.Random(1624)
        for case in range(60):
            notes = [{"text": f"Note {at}.", "read": pick.random() < 0.3, "planned": False} | pick.choice(({}, {"by": ""}, {"by": note.CHAT}, {"by": note.PICK}, {"by": note.TAKEN})) for at in range(pick.randrange(6))]
            command = pick.choice((self.override, self.send_on))
            steps = pick.choice((TEXT, REVIEWS))
            with self.subTest(case=case, notes=notes, command=command.__name__, steps=steps):
                self.setUp()
                self.to_review(steps)
                run = self.load()
                run.guidance = [dict(one) for one in notes]
                self.engine.save(run)
                command(by="principal")
                mine = [one for one in notes if not one["read"] and one.get("by") in (note.CHAT, note.PICK)]
                others = [one for one in notes if one not in mine]
                self.assertEqual(sum(event["count"] for event in self.events()), len(mine))
                if self.at() == ("working", "security"):
                    self.finish(PASS)
                if owed := [one["text"] for one in others if not one["read"]]:
                    self.assertEqual(self.at(), ("working", "build"))
                    prompt = self.prompt("build")
                    self.assertEqual([text for text in (one["text"] for one in notes) if text in prompt], owed)
                else:
                    self.assertEqual(self.at(), ("working", "pr-text"))


class ChecksBeside(Early):
    def test_findings_that_wait_for_the_checks_keep_the_note_open(self):
        self.to_review(security=True, checks=RUNNING)
        self.says("ai-review", EARLY_BLOCKS)
        note.note(self.engine, ["note", "DE-1", SAID, "--no-done-line"])
        run = self.engine.store.load("repo", "DE-1")
        self.engine._stop_run(run, "It broke.", "broken")
        self.engine.save(run)
        run = self.engine.accept(run)
        self.assertEqual((run.current["id"], run.phase, run.unread_note, self.logged("notes_closed")), ("ai-review", "checks", True, []))


if __name__ == "__main__":
    unittest.main()
