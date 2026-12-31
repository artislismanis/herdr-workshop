"""A click on a gate counts in the chat it was given in, and each answer says how it came in. features/without_me.md and features/audit.md."""

import isolation  # noqa: F401
import json
import os
import random
import sys
import threading
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import test_asks  # noqa: E402
import test_principal_box as boxes  # noqa: E402
from workshop import answers, operator, workstreams  # noqa: E402
from workshop.engine import Engine  # noqa: E402
from workshop.features import note, plan_clash, question_guard  # noqa: E402
from workshop.sources import Comment  # noqa: E402
from workshop.tools import Tools  # noqa: E402

KINDS = ("principal", "helper", "own")


class Sessions(boxes.Box):
    """A gate at r/1, and the engine as it is, less the step it would run next."""

    def setUp(self):
        super().setUp()
        for patch in (mock.patch.object(Engine, "advance", lambda _, run: run), mock.patch.object(Tools, "notify")):
            patch.start()
            self.addCleanup(patch.stop)
        self.said = []
        self.source.report = lambda key, text: self.said.append(text)
        self.source.comments = lambda key, since: []
        self.sit("principal")

    def sit(self, kind):
        """The sessions above the next hook or command, the nearest first. A script runs under none."""
        os.environ["CLAUDECODE"] = "" if kind == "script" else "1"
        principal = ("lead", str(self.store.root / "principal"))
        self.sessions = {"principal": [principal], "helper": [("helper", "/elsewhere"), principal],"own": [("mine", "/home/x")], "script": []}[kind]

    def gate(self, key="1"):
        self.source.held = ["size-s", "risk-high"]
        return self.stop(key, stands="wait", step=1, reason="Accept the plan?")

    def box(self, ref="r/1"):
        return self.told(f"Settle {ref}?", "Go")

    def waits(self, key="1"):
        run = self.store.find(f"r/{key}")
        return (run.stands, run.step) == ("wait", 1)

    def number(self, key):
        return str(next(one["number"] for one in self.listed() if one["ref"] == f"r/{key}"))

    def sources(self, key="1"):
        """The source of each answer in the log, and what and how of each intervention."""
        events = [(e["what"], e["source"]) for e in self.store.history() if e["type"] == "intervened" and e["key"] == key]
        return [e["source"] for e in answers.entries(self.store) if e["key"] == key], events

    def engine(self):
        engine = Engine(mock.MagicMock(), self.store, lambda run: self.source, mock.MagicMock())
        engine.via = ""
        return engine

    def comment(self, text):
        self.source.comments = lambda key, since: [Comment(1.0, True, "me", text)]
        engine = self.engine()
        engine.unblock(engine.store.find("r/1"))


class Clicks(Sessions):
    def test_a_click_settles_a_gate_from_each_session(self):
        for key, (kind, command) in enumerate(((kind, command) for kind in KINDS for command in ("approve", "decide")), 1):
            with self.subTest(kind=kind, command=command):
                self.gate(str(key))
                self.sit(kind)
                argv = ("approve", str(key)) if command == "approve" else ("decide", self.number(key), "yes")
                self.click(self.box(f"r/{key}"), "Accept it")
                code, _, err = self.run_main(*argv)
                self.assertEqual((code, self.waits(key), self.sources(str(key))), (0, False, (["click"], [("approve", "click")])), err)

    def test_with_no_click_on_it_a_gate_command_of_a_session_changes_nothing(self):
        self.gate()
        for kind in KINDS:
            self.sit(kind)
            number = self.number("1")
            for clicked in (False, True):
                if clicked:
                    self.click(self.box(), "Accept it")
                for way in [("send-to", "1", "no"), *([] if clicked else [("approve", "1"), ("decide", number, "yes")])]:
                    with self.subTest(kind=kind, clicked=clicked, way=way):
                        code, _, err = self.run_main(*way)
                        for named in ("question box that names r/1", "start a new session", "The board or your own terminal"):
                            self.assertIn(named, err)
                        self.assertEqual((code != 0, self.waits(), self.sources()), (True, True, ([], [])))
            self.click(self.box(), "Not now")

    def test_a_gate_command_of_a_session_needs_its_own_click(self):
        """A rule that always holds, on generated sessions, clicks, commands and words."""
        rolls = random.Random(11)
        self.gate()
        said = ["Accept it", "Add a test", "Split it", "Use Rīga's way"]
        clicked = gave = None
        for _ in range(120):
            if (roll := rolls.random()) < 0.4:
                self.sit(rolls.choice(KINDS))
                clicked = rolls.choice(said) if roll < 0.3 else None
                gave = self.sessions[0]
                self.click(self.box(), "Not now" if clicked is None else clicked if clicked == "Accept it" else f"Send back: {clicked}")
            kind, picked = rolls.choice((*KINDS, "script")), rolls.choice(said)
            self.sit(kind)
            argv = ("approve", "1") if picked == "Accept it" else ("send-to", "1", picked)
            sent = []
            with mock.patch.object(Engine, "approve", lambda _, run, places="": sent.append(1) or run), mock.patch.object(Engine, "reject", lambda _, run, note, to="": sent.append(1) or run):
                self.run_main(*argv)
            with self.subTest(kind=kind, clicked=clicked, argv=argv):
                self.assertEqual(bool(sent), kind == "script" or picked == clicked and gave in self.sessions)
            if sent and kind != "script":
                clicked = None

    def test_the_board_and_a_terminal_need_no_click_and_a_comment_settles_no_gate(self):
        self.gate()
        self.sit("script")
        self.comment("/ai approve")
        self.assertTrue(self.waits())
        self.assertIn("A comment settles no gate", self.said[-1])
        with mock.patch("sys.stdin", SimpleNamespace(isatty=lambda: True, read=str)):
            code, _, err = self.run_main("approve", "1")
        self.assertEqual((code, self.sources()[0]), (0, ["terminal"]), err)
        self.gate("3")
        self.sit("own")
        code, _, err = self.run_main("approve", "3", via="board")
        self.assertEqual((code, self.sources("3")), (0, (["board"], [("approve", "board")])), err)

    def test_a_rethink_at_a_gate_takes_no_other_click_and_none_on_the_board(self):
        self.gate()
        went = []
        with mock.patch.object(Engine, "rethink", lambda _, run, note="": went.append(note) or run):
            for kind in KINDS:
                self.sit(kind)
                self.click(self.box(), "Split it")
                self.assertNotEqual(self.run_main("rethink", "1", "Split it")[0], 0, kind)
            self.assertEqual((self.waits(), went), (True, []))
            for kind, via in (("own", "board"), ("script", "")):
                self.sit(kind)
                code, _, err = self.run_main("rethink", "1", "Split it", via=via)
                self.assertEqual(code, 0, err)
        self.assertEqual(went, ["Split it", "Split it"])

    def test_a_note_takes_a_run_off_its_gate_only_from_the_person_or_a_clash(self):
        steps = [{"id": one, "kind": "agent", "prompt": f"{one}.md"} for one in ("tasks", "acceptance-tests", "build")]
        line = ("Change it", "--done-line", "1", "It works well.")

        def at_the_push():
            run = self.gate()
            run.pipeline, run.step, run.worktree = {"name": "delivery", "steps": [*steps, {"id": "ci", "kind": "ci"}]}, 3, str(self.store.root)
            run.guidance = []
            self.store.save(run)
            self.store.files(run).mkdir(parents=True, exist_ok=True)
            (self.store.files(run) / "tasks.md").write_text("# 1\n\n## Done when\n\n- It works.\n\nVERDICT: READY\n", encoding="utf-8")

        def left():
            run = self.store.find("r/1")
            return run.current["id"], [one["text"] for one in run.guidance], "It works well." in (self.store.files(run) / "tasks.md").read_text(encoding="utf-8")

        at_the_push()
        for kind in KINDS:
            self.sit(kind)
            code, _, err = self.run_main("note", "1", *line)
            self.assertEqual((code != 0, left()), (True, ("ci", [], False)), err)
            self.assertIn("settle the gate first", err)
        code, _, err = self.run_main("note", "1", "Mind the lock", "--no-done-line")
        self.assertEqual((code, left()), (0, ("ci", ["Mind the lock"], False)), err)
        at_the_push()
        self.sit("script")
        code, _, err = self.run_main("note", "1", *line)
        self.assertEqual((code, left()[0], left()[2]), (0, "acceptance-tests", True), err)
        at_the_push()
        engine = self.engine()
        engine.claude = True
        note.note(engine, ["note", "r/1", *line], note.PICK)
        self.assertEqual((left()[0], left()[2]), ("acceptance-tests", True))

    def test_the_last_click_of_two_sessions_holds_for_one_use(self):
        self.gate()
        for kind, picked in (("own", "Split it"), ("helper", "Accept it")):
            self.sit(kind)
            self.click(self.box(), picked)
        self.assertNotEqual(self.run_main("send-to", "1", "Split it")[0], 0)
        self.click(self.box(), "Not now")
        self.assertNotEqual(self.run_main("approve", "1")[0], 0)
        self.click(self.box(), "Accept it")
        self.sit("own")
        self.assertIn("The click there does not count, as it counts in the chat it was given in alone", self.run_main("approve", "1")[2])
        self.sit("helper")
        self.assertEqual(self.run_main("approve", "1")[0], 0)
        self.gate()
        self.assertNotEqual(self.run_main("approve", "1")[0], 0)

    def test_two_copies_of_the_hook_save_one_click(self):
        """The same result when run twice, on generated picks. Both copies read the note before either takes it."""
        rolls = random.Random(5)
        self.gate()
        read = question_guard.read_state
        for _ in range(20):
            picked = rolls.choice(("Accept it", "Send back: split it", "Not now"))
            box = self.box()
            self.assertEqual((self.ask(box), self.hook("PreToolUse", **self.call)[1]), ("", ""))
            event = self.call | {"tool_response": {"answers": {box[0]: picked}}}
            both, said = threading.Barrier(2), []

            def held(store, file):
                found = read(store, file)
                both.wait(timeout=10)
                return found

            with mock.patch.object(question_guard, "read_state", held):
                copies = [threading.Thread(target=lambda: said.append(question_guard.after(self.engine(), event))) for _ in range(2)]
                for copy in copies:
                    copy.start()
                for copy in copies:
                    copy.join()
            with self.subTest(picked=picked):
                self.assertEqual((sorted(map(len, said)), len(self.files())), ([0, 1], int(picked != "Not now")))

    def test_a_live_run_limits_the_principal_alone(self):
        self.gate()
        self.save("9", stands="working")
        other = ("Tea or coffee?", [("Tea", ""), ("Coffee", "")])
        self.assertIn("Refused: a dialog stops this chat", self.ask(other))
        for kind in ("helper", "own"):
            self.sit(kind)
            self.assertEqual((self.ask(other), self.ask(("Queue r/7?", [("Queue r/7", "")])), self.files()), ("", "", []), kind)

    def test_a_box_in_a_run_agent_a_talk_or_a_lead_saves_nothing(self):
        self.gate()
        tree = Path.home() / ".herdr" / "worktrees" / "r" / "w"
        tree.mkdir(parents=True, exist_ok=True)
        self.save("9", stands="working", worktree=str(tree))
        records = self.store.root / "agent-settings" / "sessions"
        records.mkdir(parents=True)
        for role in ("run", "talk"):
            (records / f"a-{role}.guard").write_text(json.dumps({"role": role, "grant": []}), encoding="utf-8")
        lead = self.store.root / workstreams.FOLDER / "x"
        box = ("Settle r/1?", [("Go", "")])
        for who, session in (("run agent", ("a-run", "/x")), ("talk", ("a-talk", "/x")), ("lead", ("l", str(lead))), ("agent with no record", ("", str(tree)))):
            self.sessions = [session]
            with self.subTest(who=who):
                self.assertEqual((self.ask(box), self.answer({box[0]: "Go"}), self.files()), ("", "", []))


class Sources(Sessions):
    def test_a_script_and_a_comment_name_their_source_and_the_audit_log_names_a_click(self):
        self.gate()
        self.click(self.box(), "Accept it")
        self.run_main("approve", "1")
        code, out, err = self.run_main("audit", "verify")
        self.assertEqual(code, 0, out + err)
        self.assertIn('"by": "click"', (self.store.root / "audit.jsonl").read_text(encoding="utf-8"))
        self.sit("script")
        self.gate("3")
        self.run_main("send-to", "3", "Split it")
        self.assertEqual(self.sources("3"), (["session"], [("reject", "session")]))
        with mock.patch.dict(test_asks.PIPELINE, {"steps": [{"id": "ci", "kind": "ci"}]}), mock.patch.object(Engine, "_push_ci", return_value=False):
            self.stop("4", stands="wait", step=0, reason="Push the fix?")
            code, _, err = self.run_main("approve", "4")
        self.assertEqual((code, self.sources("4")[1]), (0, [("approve", "session")]), err)
        for text in ("Use the new table.", "/ai answer Use the new table.", "/ai retry try again"):
            with self.subTest(text=text):
                self.stop("1", stands="stop", step=0, reason="Which table?")
                self.comment(text)
                self.assertEqual([kept[-1] for kept in self.sources()], ["comment", ("retry" if "retry" in text else "answer", "comment")])

    def test_the_source_reads_back_as_written(self):
        """Round trip, on generated entries."""
        rolls = random.Random(3)
        run = SimpleNamespace(repo="r", key="1", repo_path="/", reason="Which?")
        written = []
        with mock.patch.object(self.store, "events", return_value=[]):
            for _ in range(60):
                written.append(("".join(rolls.choices("aā \"'\\\n{}", k=8)), rolls.choice((*answers.GIVEN, "session"))))
                answers.record(self.store, run, "answer", written[-1][0], "person", "Which?", True, written[-1][1])
        self.assertEqual([(e["answer"], e["source"]) for e in answers.entries(self.store)], written)

    def test_only_what_a_person_gave_is_their_answer(self):
        run = SimpleNamespace(repo="r", key="1")
        entry = {"repo": "r", "key": "1", "by": "person", "asked": True, "stop": 1, "question": "Which?", "act": "answer", "answer": "Yes"}
        for source, theirs in (*((one, True) for one in answers.GIVEN), ("session", False), (None, False), (7, False), ("odd", False), (["click"], False), ("absent", True)):
            (self.store.root / answers.LOG).write_text(json.dumps(entry | ({} if source == "absent" else {"source": source})) + "\n", encoding="utf-8")
            with self.subTest(source=source):
                self.assertEqual(answers.settled(self.store, run), [("Which?", ["Yes"])] if theirs else [])

    def test_no_session_answer_is_worded_as_the_persons(self):
        run = self.gate()
        for source, theirs in (("session", False), ("terminal", True)):
            (self.store.root / answers.LOG).write_text("", encoding="utf-8")
            answers.record(self.store, run, "answer", "Yes", "person", "Which?", True, source)
            asked = []
            engine = self.engine()
            engine.tools.claude = lambda prompt, *_, **__: asked.append(prompt) or {"result": '{"proposals": []}'}
            engine.store.note = lambda *_, **__: None
            operator.consult_proposals(engine, {})
            with self.subTest(source=source):
                self.assertEqual("what a person answered the team's runs" in asked[0], theirs)
                self.assertIn("you gave an answer" if theirs else "an answer or a note was given", plan_clash.decided(engine, self.store.load("r", "1")))
                engine.person = theirs
                self.stop("3", stands="stop", step=0, reason="Which rule?", plan_clash={"asked": True})
                with mock.patch.object(engine, "_send_answer", side_effect=lambda run, *_: run), mock.patch.object(engine, "full", return_value=False):
                    self.assertEqual(engine.answer(engine.store.find("r/3"), "The first one.").plan_clash["by"], "person" if theirs else "")


if __name__ == "__main__":
    unittest.main()
