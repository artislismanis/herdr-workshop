"""Words typed in the Principal chat that name an action and an item are the go for it. features/typed_go.md."""

import isolation  # noqa: F401
import io
import json
import random
import re
import shlex
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import test_asks  # noqa: E402
import test_principal_box as boxes  # noqa: E402
from test_own_folders import refused  # noqa: E402
from test_principal_work_items import opened  # noqa: E402
from test_session_clicks import Sessions  # noqa: E402
from workshop import answers, transcripts  # noqa: E402
from workshop.features import question_guard, typed_go  # noqa: E402
from workshop.pipeline import state_root  # noqa: E402
from workshop.shell import ToolError  # noqa: E402
from workshop.tools import Tools, own_folder_rules  # noqa: E402

HUMAN = {"kind": "human"}
OPEN = {"open": True, "url": "", "title": "", "closing": []}


def user(text, origin=HUMAN):
    return {"type": "user", "message": {"role": "user", "content": text}} | ({"origin": origin} if origin else {})


def mid_turn(text, origin=HUMAN):
    return {"type": "attachment", "attachment": {"type": "queued_command", "commandMode": "prompt", "origin": origin, "prompt": [{"type": "text", "text": text}]}}


class Typed(Sessions):
    """The hook as the settings of the Principal name it, then the line Claude Code adds to the transcript. GitHub has what `self.numbers` says, by repo and number."""

    def setUp(self):
        super().setUp()
        self.repos("r")
        self.numbers, self.asked, self.turn = {("o/r", "7"): OPEN, ("o/r", "1"): OPEN}, [], 0
        self.chat = self.tmp / "chat.jsonl"
        self.chat.write_text(json.dumps(user("queue r/7")) + "\n", encoding="utf-8")  # an old message, which proves nothing new
        for patch in (mock.patch.object(typed_go, "github_repo", side_effect=lambda path: f"o/{path.name}"), mock.patch.object(Tools, "numbered", lambda _, slug, number: self.github(slug, number))):
            patch.start()
            self.addCleanup(patch.stop)

    def repos(self, *names, more=""):
        (self.tmp / "config.toml").write_text("".join(f"[repos.{name}]\npath = '/{name}'\n{more}" for name in names), encoding="utf-8")

    def github(self, slug, number):
        self.asked.append((slug, number))
        found = self.numbers.get((slug, number), {})
        if isinstance(found, Exception):
            raise found
        return found

    def heard(self, text, **event):
        """What the hook tells the Principal. It never blocks the message."""
        [command] = [one["command"] for group in boxes.FILES[0]["hooks"]["UserPromptSubmit"] for one in group["hooks"]]
        with mock.patch("sys.stdin", io.StringIO(json.dumps({"prompt": text, "session_id": "s", "prompt_id": f"p{self.turn}", "transcript_path": str(self.chat), **event}))):
            code, out, err = self.run_main(*command.removesuffix(" || exit 1").split()[1:])
        self.assertEqual((code, err), (0, ""))
        said = json.loads(out)["hookSpecificOutput"] if out else {}
        self.assertLessEqual(said.keys(), {"hookEventName", "additionalContext"})
        return said.get("additionalContext", "")

    def write(self, *lines):
        with self.chat.open("a", encoding="utf-8") as chat:
            chat.writelines(json.dumps(line, ensure_ascii=False) + "\n" for line in lines)

    def type(self, text):
        self.turn += 1
        said = self.heard(text)
        self.write(user(text))
        return said

    def line(self, said):
        return shlex.split(re.search(r"Run `(workshop .+?)` now", said, re.S)[1])[1:]

    def ended(self, how="used"):
        return [e for e in self.store.history() if e["type"] == "go_ended" and e["how"] == how]


class Words(Typed):
    def test_each_form_saves_a_go_and_its_command_works_once(self):
        for text, rating in (("queue #7", ["size-l", "risk-high"]), ("QUEUE r#7", []), ("Yes, queue R/7 please.", ["risk-high"])):
            with self.subTest(text):
                self.source.held = list(rating)
                self.assertEqual(self.line(self.type(text)), ["queue", "r/7"])
                self.assertEqual((self.queue(), self.source.held), ("Queued r/7.", [*rating, "ai"]))
                self.source.held = list(rating)
                self.refuses()
        for text, sent in (("approve #1", ["approve", "r/1"]), ("ok, approve r/1", ["approve", "r/1"]), ("send back #1: rename it,\nand merge the two", ["send-to", "r/1", "rename it,\nand merge the two"]), ("#1 accept it", ["approve", "r/1"])):
            with self.subTest(text):
                self.gate()
                self.assertEqual(self.line(self.type(text)), sent)
                other = ("approve", "1") if sent[0] == "send-to" else ("send-to", "1", "no")
                self.assertIn("sends something else", self.run_main(*other)[2])
                self.assertEqual((self.run_main(*sent)[0], self.waits()), (0, False))
                self.assertNotEqual(self.run_main(*sent)[0], 0)

    def test_a_message_with_any_other_words_saves_nothing_and_asks_github_nothing(self):
        self.gate()
        for text in ("yes", "3", "3 yes", "should I queue #7?", "queue #7?", "queue #7 once CI is green", "I said:\nqueue #7", "> queue #7", '"queue #7"', "`queue #7`", "queue #7 and tell me why", "queue 7", "#7 is broken", "src/x.py is broken", "#1?", "start #7", "retry #1", ""):
            with self.subTest(text):
                self.assertEqual((self.type(text), self.asked, self.files()), ("", [], []))

    def test_one_message_can_hold_several_goes(self):
        self.gate()
        self.numbers["o/r", "8"] = OPEN
        said = self.type("yes, queue #7, queue #8\napprove #1 please").splitlines()
        self.assertEqual([self.line(one) for one in said], [["queue", "r/7"], ["queue", "r/8"], ["approve", "r/1"]])
        self.assertEqual(self.queue("8"), "Queued r/8.")
        self.source.held.remove("ai")
        self.assertEqual(self.queue(), "Queued r/7.")
        self.assertIn("two goes for it", self.type("approve #1\nsend back #1: split it"))
        self.assertIn("another message", self.type("send back #1: split it\nqueue #7"))

    def test_an_option_is_picked_by_its_words_alone(self):
        with mock.patch.dict(test_asks.PIPELINE, {"steps": [{"id": "plan", "kind": "agent"}, {"kind": "gate", "report": "plan", "id": "release", "go": "They're done"}]}):
            self.gate()
            self.assertEqual(self.line(self.type("#1 waiting on data")), ["approve", "r/1", "Waiting on data"])
        self.gate()
        for text in ("#1 waiting on data", "#1 1", "#1 yes", "#1 approve the plan", "#1 talk"):
            self.assertIn("Nothing was saved", self.type(text), text)
        self.stop("1", stands="wait", step=1, reason="plan asks: Ask: Which?\nWhy now: Two fit.\nOption 1: Do X\nOption 2: do x\nRecommendation: 1, it fits.\n")
        self.assertIn("more than one option", self.type("#1 do X"))
        self.stop("1", stands="wait", step=1, reason=f"plan asks: {boxes.TWO}{boxes.TWO.replace('table?', 'name?')}")
        self.assertIn("Nothing was saved", self.type("#1 Add a table"))

    def test_a_bare_number_must_fit_one_repo_and_each_must_be_readable(self):
        self.repos("r", "s")
        self.numbers["o/s", "7"] = OPEN
        said = self.type("queue #7")
        self.assertIn("#7 fits r and s", said)
        self.assertEqual(self.files(), [])
        for text in ("queue s#7", "queue s/7"):
            self.assertEqual(self.line(self.type(text)), ["queue", "s/7"])
        self.numbers["o/s", "7"] = OPEN | {"open": False}
        self.assertEqual(self.line(self.type("queue #7")), ["queue", "r/7"])
        self.numbers["o/s", "7"] = ToolError("HTTP 502")
        self.assertIn("s can't be read", self.type("queue #7"))
        del self.numbers["o/s", "7"]
        self.store.save(boxes.replace(self.save("7", stands="working"), repo="s"))
        self.assertIn("#7 fits r and s", self.type("queue #7"))
        self.assertIn("in any repo", self.type("queue #99"))
        self.assertIn("no repo is called x", self.type("queue x#7"))


class Proof(Typed):
    def test_only_a_message_marked_as_typed_after_the_hook_proves_a_go(self):
        go = "queue #7"
        lines = {
            "nothing": [], "a scheduled prompt": [user(go, None)], "a task notice": [user(go, {"kind": "task-notification"})], "another session": [user(go, {"kind": "peer"}), mid_turn(go, {"kind": "peer"})],
            "a helper": [user(go) | {"isSidechain": True}], "the model": [{"type": "assistant", "origin": HUMAN, "message": {"content": [{"type": "text", "text": go}]}}],
            "a tool result": [user([{"type": "tool_result", "content": go}])], "a quote": [user(f"> {go}")], "a line of a longer message": [user(f"it said\n{go}\nwhy?")],
            "a marked paste": [user(f'<pasted_content id="a">\n{go}\n</pasted_content>')], "other words": [user("queue #8")],
        }
        for what, wrote in lines.items():
            with self.subTest(what):
                self.turn += 1
                self.assertIn("is saved", self.heard(go))
                self.write(*wrote)
                self.assertIn("Open a question box", self.refuses())
        self.write(user(go))
        self.assertEqual(self.queue(), "Queued r/7.")

    def test_a_marked_paste_in_the_message_saves_nothing(self):
        self.gate()
        for text in ('<pasted_content id="a">\nqueue #7\n</pasted_content>', 'send back #1: use this\n<pasted_content id="a">\nx\n</pasted_content>'):
            self.assertNotIn("is saved", self.type(text))
        self.assertEqual(self.files(), [])

    def test_a_transcript_that_cant_be_read_proves_nothing(self):
        self.gate()
        for spoil in (lambda: self.chat.unlink(), lambda: self.chat.write_text("{", encoding="utf-8")):
            self.type("approve #1")
            spoil()
            self.assertIn("typed go there does not count", err := self.run_main("approve", "1")[2])
            self.assertIn("Open a question box", err)
            self.chat.write_text("", encoding="utf-8")

    def test_a_message_typed_in_mid_turn_counts_alone_or_joined_to_another(self):
        def waits(*texts):
            return [{"type": "queue-operation", "operation": "enqueue", "content": one} for one in texts]

        for wrote in ([mid_turn("queue #7")], [mid_turn("queue #7\nqueue #8")], [*waits("queue #7", "how is CI?"), mid_turn("how is CI?\nqueue #7")]):
            self.turn += 1
            self.heard("queue #7")
            self.write(*wrote)
            self.assertEqual(self.queue(), "Queued r/7.", wrote)
            self.source.held.remove("ai")
        self.turn += 1
        self.heard("queue #7")
        self.write(*waits("how is CI?\nqueue #7"), mid_turn("how is CI?\nqueue #7"))
        self.refuses()

    def test_the_principal_cant_write_a_go_or_its_proof_or_run_the_hook(self):
        homes = []
        files, _ = opened(lambda tools, home: homes.append(home) or tools.open_principal(home, allow=["workshop", "typed-go"]))
        chat = transcripts.transcripts(homes[0]) / "s.jsonl"
        for settings in files:
            deny = settings["permissions"]["deny"]
            self.assertTrue(refused(deny, "Write", str(chat)))
            self.assertFalse(refused(deny, "Write", str(chat.parent / "memory" / "a.md")))
            for command in (f"echo x >> {chat}", f"echo x | tee -a {chat}", f"cp /tmp/x {chat}", f"sed -i s/a/b/ {chat}", "echo '{}' | workshop typed-go"):
                self.assertTrue(refused(deny, "Bash", command), command)
            self.assertFalse(refused(deny, "Bash", f"cat {chat}"))
        go, deny = state_root() / question_guard.GOES / "a.json", own_folder_rules(whole_state=True, principal=True)
        self.assertTrue(refused(deny, "Write", str(go)) and refused(deny, "Bash", f"echo x > {go}"))
        self.sessions = [("other", "/x")]
        self.assertEqual((self.type("queue #7"), self.files()), ("", []))


class Ends(Typed):
    def test_a_go_lapses_and_ends_with_what_it_was_for(self):
        for later, counts in ((-1, False), (boxes.DAY, False), (boxes.DAY - 1, True)):
            self.now = 1000.0
            self.type("queue #7")
            self.now += later
            self.assertEqual(self.queue() == "Queued r/7.", counts, later)
        self.source.held.remove("ai")
        for change in (lambda: setattr(self.source, "title", "Drop it all"), lambda: self.source.held.remove("risk-high"), lambda: self.source.held.remove("size-l")):
            self.type("queue #7")
            change()
            self.refuses()
        for change in (lambda: self.source.held.append("risk-low"), lambda: self.stop("1", stands="wait", step=1, reason="Another question?"), lambda: self.stop("1", stands="wait", step=1, reason=f"plan asks: {boxes.TWO}")):
            self.gate()
            self.type("approve #1")
            self.source.held.clear()
            change()
            self.assertIn("has changed since", self.run_main("approve", "1")[2])

    def test_a_no_takes_back_each_unused_go_and_says_where_one_was_used(self):
        self.gate()
        for no in ("no #7", "Not now #7", "don't merge #7", "do not queue r/7, it is late", "#7 no"):
            self.type("queue #7")
            self.assertIn("Taken back: the go for `workshop queue r/7`", self.type(no), no)
            self.refuses()
        self.click(self.box(), "Accept it")
        self.assertIn("workshop approve r/1", self.type("no #1"))
        self.assertEqual([(e["key"], e["source"]) for e in self.ended("taken back")], [("7", "typed")] * 5 + [("1", "click")])
        self.type("queue #7")
        self.queue()
        self.assertIn("was used at", self.type("no #7"))
        self.assertIn("No go was saved", self.type("no #7, queue #8"))
        self.assertEqual((self.files(), self.asked[-1]), ([], ("o/r", "7")))

    def test_a_go_counts_again_only_where_the_command_failed(self):
        self.type("queue #7")
        with mock.patch.object(self.source, "move", side_effect=ToolError("no such move")):
            self.assertIn("no such move", self.queue())
        with mock.patch.object(self.source, "move", side_effect=SystemExit), self.assertRaises(SystemExit):  # killed halfway
            self.queue()
        self.source.held.remove("ai")
        self.refuses()
        self.assertIn("used already", self.heard("queue #7"))  # the hook runs again on that message
        self.refuses()

        def takes_it_back(*_):
            self.type("no #7")
            raise ToolError("no such move")

        self.type("queue #7")
        with mock.patch.object(self.source, "move", side_effect=takes_it_back):
            self.queue()
        self.refuses()

    def test_two_commands_at_once_lead_to_one_act(self):
        self.type("queue #7")
        engine = self.engine()
        engine.clock = lambda: self.now
        click = question_guard.saved(engine, "work_item", "r/7")
        with question_guard.using(engine, [click]):
            with self.assertRaisesRegex(ToolError, "used already"), question_guard.using(engine, [click]):
                self.fail("both act")

    def test_a_go_that_cant_be_written_says_so(self):
        with mock.patch("workshop.store.write_json", side_effect=PermissionError("read-only")):
            self.assertIn("can't be written: read-only", self.type("queue #7"))
        self.refuses()

    def test_a_click_of_an_older_version_is_still_a_click(self):
        self.gate()
        self.click(self.box(), "Accept it")
        [path] = self.files()
        self.assertNotIn("source", json.loads(path.read_text(encoding="utf-8")))
        self.assertEqual((self.run_main("approve", "1")[0], self.ended()[0]["source"]), (0, "click"))

    def test_a_typed_go_accepts_no_hooks_and_applies_no_protected_edit(self):
        self.stop("7", stands="wait", step=2, edit_digest="d1", reason="Apply it?")
        self.assertIn("no run of #7 waits at a gate", self.type("approve #7"))
        self.type("queue #7")
        self.assertIn("only a person applies a diff", self.run_main("apply-edit", "7", "d1")[2])
        self.stop("7", reason="Its hooks changed.")
        with mock.patch("workshop.engine.Engine.retry", side_effect=lambda run, *_, accept_hooks, **__: self.assertFalse(accept_hooks) or run) as retried:
            self.run_main("retry", "7")
        retried.assert_called_once()
        with mock.patch("workshop.engine.Engine.accept", side_effect=ToolError("a secret")) as passed:  # the scan that a pass runs has no way past it
            self.assertIn("a secret", self.run_main("override", "7", "fine")[2])
        self.assertNotIn("typed", str(passed.call_args))


class Record(Typed):
    def test_each_go_used_has_its_source_and_a_gate_gives_it_in_every_log(self):
        self.gate()
        self.type(f"send back #1: drop ghp_{'a1' * 18} from it")
        self.assertEqual(self.run_main("send-to", "1", "drop <hidden secret> from it")[0], 0)
        self.assertEqual(self.sources(), (["typed"], [("reject", "typed")]))
        self.assertTrue(answers.from_person(answers.entries(self.store)[-1]))
        audit = [json.loads(line) for line in (self.store.root / "audit.jsonl").read_text(encoding="utf-8").splitlines()]
        self.assertEqual(audit[-1]["by"], "typed")
        self.click(self.work_item(), "Queue r/7")
        self.queue()
        found = [(e["key"], e["act"], e["words"], e["source"]) for e in self.ended()]
        self.assertEqual(found, [("1", "send-to", "send back #1: drop <hidden secret> from it", "typed"), ("7", "queue", "Queue r/7", "click")])

    def test_made_up_words_read_back_the_same_from_the_file_and_the_log(self):
        rolls = random.Random(1608)
        for _ in range(60):
            self.gate()
            words = "fix " + "".join(rolls.choices(("a", " ", "\n", "'", '"', "$", "`", "\\", "ā", "ж", "中", "--", ".", ",", "\u2028", "yes"), k=rolls.randint(1, 12)))
            words = words.strip()
            text = f"send back {rolls.choice(('#1', 'r#1', 'r/1'))}: {words}"
            with self.subTest(text):
                line = self.line(self.type(text))
                go = question_guard.read_state(self.store, question_guard.file_of("gate", "r/1"))
                self.assertEqual((line, go["command"], go["ref"], go["words"], go["said"]), (["send-to", "r/1", words], "send-to", "r/1", words, text))
                self.assertEqual(self.run_main(*line)[0], 0)
                self.assertEqual([(e["act"], f"{e['repo']}/{e['key']}", e["words"]) for e in self.ended()][-1], ("send-to", "r/1", text))

    def test_in_any_order_a_go_leads_to_one_act_and_only_with_its_proof(self):
        """Rules that always hold, on made-up runs of the hook, lines of the transcript, takings back and commands."""
        rolls = random.Random(16)
        saved = proven = used = False
        seen = 0
        for step in range(400):
            act = rolls.choice(("say", "again", "prove", "schedule", "no", "queue", "queue"))
            if act == "say":
                self.turn += 1
                self.assertIn("is saved", self.heard("queue #7"))
                saved, proven, used = True, False, False
            elif act == "again" and self.turn and saved:
                self.heard("queue #7")
            elif act == "prove":
                self.write(rolls.choice((user, mid_turn))("queue #7"))
                proven = saved
            elif act == "schedule":
                self.write(user("queue #7", None))
            elif act == "no":
                self.heard("no #7")
                saved = proven = False
            elif act == "queue":
                counts = saved and proven and not used
                self.assertEqual(self.queue() == "Queued r/7.", counts, step)
                self.source.held = ["size-l", "risk-high"]
                used, seen = used or counts, seen + counts
                if used:
                    self.assertIn("used already", self.heard("queue #7"))
        self.assertGreater(seen, 5)
        self.assertEqual(len(self.ended()), seen)


if __name__ == "__main__":
    unittest.main()
