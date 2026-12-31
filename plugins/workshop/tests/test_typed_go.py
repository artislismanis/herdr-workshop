"""Words typed in the Principal chat that name an action and an item are the go for it. features/typed_go.md."""

import isolation  # noqa: F401
import contextlib
import io
import json
import random
import re
import shlex
import subprocess
import sys
import unittest
from dataclasses import replace
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import test_asks  # noqa: E402
import test_tick_merge_calls  # noqa: E402
import test_principal_box as boxes  # noqa: E402
import test_without_me  # noqa: E402
from cli_patch import cli_patch  # noqa: E402
from test_own_folders import refused  # noqa: E402
from test_principal_work_items import opened  # noqa: E402
from test_session_clicks import Sessions  # noqa: E402
from test_without_me import URL  # noqa: E402
from workshop import acting, answers, merging, shell, transcripts  # noqa: E402
from workshop.engine_base import BASES, CANCELLED, MERGING, UPDATES  # noqa: E402
from workshop.features import asks, key_files, question_guard, second_check, typed_go  # noqa: E402
from workshop.merging import cancel, finish_merges, merge  # noqa: E402
from workshop.pipeline import config, state_root  # noqa: E402
from workshop.shell import ToolError  # noqa: E402
from workshop.tools import Tools, own_folder_rules  # noqa: E402

HUMAN = {"kind": "human"}
NUMBERED = Tools.numbered
OPEN = {"open": True, "url": "", "title": ""}
PULL = OPEN | {"url": URL, "title": "A change"}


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
        self.chat = self.transcript()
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

    def counting(self):
        """The item of each saved go that a command in this chat would take."""
        engine = self.engine()
        engine.clock = lambda: self.now
        saved = [json.loads(path.read_text(encoding="utf-8")) for path in self.files()]
        return sorted(go["ref"] for go in saved if question_guard.saved(engine, config(), go["kind"], go["ref"]))

    def forget(self):
        for path in self.files():
            path.unlink()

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
        for text in ("yes", "3", "3 yes", "should I queue #7?", "queue #7?", "queue #7 once CI is green", "> queue #7", '"queue #7"', "`queue #7`", "#7 is broken", "#7 is broken\nr/8 is too\nthanks", "src/x.py is broken", "#1?", "start #7", "retry #1", ""):
            with self.subTest(text):
                self.assertEqual((self.type(text), self.asked, self.files()), ("", [], []))
        self.assertIn("7 names no open decision", self.type("queue 7"))
        self.assertEqual((self.asked, self.files()), ([], []))
        for text in ("I said:\nqueue #7", "queue #7 and tell me why", "yes\nqueue #7", "queue #7\n\n#1?", "#1 accept it\nonce r#8 is in"):  # with a go in it, the reply says so
            with self.subTest(text):
                self.assertIn("the message holds other words too", self.type(text))
                self.assertEqual((self.asked, self.files()), ([], []))

    def test_a_message_saves_each_of_its_goes_or_none(self):
        """A line of talk before, between or after the goes, for each kind of go. 7 is open, 8 is too, 1 waits at a gate and 99 is unknown."""
        self.gate()
        self.numbers["o/r", "8"] = OPEN
        talk = [f"{item} {words}" for item in ("#7", "#8", "#1", "#99", "r/7", "x#7") for words in ("needs a green CI first", "once CI is green")]
        for goes in (["queue #7"], ["approve #1"], ["#1 accept it"], ["send back #1: split it"], ["queue #7", "approve #1"], ["queue #7", "queue #8"]):
            for line in talk:
                for at in range(len(goes) + 1):
                    text = "\n".join([*goes[:at], line, *goes[at:]])
                    if text.startswith("send back"):  # the line is part of the change
                        continue
                    with self.subTest(text):
                        said = self.type(text)
                        self.assertIn("No go of the message was saved", said)
                        self.assertNotIn("Run `", said)
                        self.assertEqual(self.files(), [])
        for text in ("queue #7\nqueue #99", "queue #99\nqueue #7", "queue #7\napprove #8", "queue #7, approve #1\nsend back #1: split it", "queue #7\nsend back #1: split it\n#7 needs CI first", "queue #7\nsend back #1: split it\n\nplease don't queue #7"):
            with self.subTest(text):
                said = self.type(text)
                self.assertRegex(said, "No go (of the message )?was saved")
                self.assertEqual((said.count("Run `"), self.files()), (0, []))
        said = self.type("queue #7\n\nqueue #8, please\nsend back #1: split it")
        self.assertEqual((said.count("Run `"), len(self.files())), (3, 3))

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
        self.stop("1", stands="wait", step=1, reason="plan asks: Ask: Which?\nWhy now: Two fit.\nOption 1: Split it\nOption 2: Do not split it\nRecommendation: 1, it fits.\n")
        self.assertEqual(self.line(self.type("#1 do not split it"))[-1], "Do not split it")  # an option with a word of refusal is still that option
        self.stop("1", stands="wait", step=1, reason="plan asks: Ask: Split it?\nWhy now: It is big.\nOption 1: Yes\nOption 2: No\nRecommendation: 1, it fits.\n")
        self.forget()
        self.assertEqual((self.type("#1 no").count("Run `"), self.files()), (0, []))  # a no, also where an option has that name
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
        self.store.save(replace(self.save("7", stands="working"), repo="s"))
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
            "a paste in a change": [user(f'send back #1: do it\n<pasted_content id="a">\n{go}\n</pasted_content>')],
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

    def test_a_message_typed_in_mid_turn_counts_alone_and_never_joined_to_another(self):
        def waits(*texts):
            return [{"type": "queue-operation", "operation": "enqueue", "content": one} for one in texts]

        for wrote in ([user("how is CI?"), *waits("queue #7", "how is CI?"), mid_turn("how is CI?\nqueue #7")], [*waits("queue #7", "queue #8"), mid_turn("queue #7\nqueue #8")]):
            self.turn += 1
            self.heard("queue #7")
            self.write(*wrote)
            self.assertIn("type it again by itself", self.refuses())
        self.turn += 1
        self.heard("queue #7")
        self.write(*waits("queue #7"), mid_turn("queue #7"))
        self.assertEqual(self.queue(), "Queued r/7.")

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

    def test_after_a_no_the_command_of_an_unused_go_is_refused(self):
        self.gate()
        for no in ("no #7", "Not now #7", "don't merge #7", "do not queue r/7, it is late", "#7 no", "#7 not now, thanks", "Wait with r#7 and/or #8", "hold on.\nIs #7 ready?", "I can\u2019t see why #7 is late", "cancel https://github.com/o/r/issues/7"):
            with self.subTest(no):
                self.type("queue #7")
                self.assertEqual((self.type(no), len(self.files())), ("", 1))
                self.assertIn("The typed go there does not count, as the person said no after it", self.refuses())
        self.click(self.box(), "Accept it")
        self.assertEqual(self.type("no #1"), "")
        self.assertIn("The click there does not count, as the person said no after it", self.run_main("approve", "1")[2])
        self.assertEqual(self.ended("taken back"), [])
        self.type("queue #7")
        self.queue()
        self.assertIn("No go was saved", self.type("no #7, queue #8"))
        self.type("queue #7")
        self.assertEqual(self.line(self.type("send back #1: rename it\nand do not touch #7")), ["send-to", "r/1", "rename it\nand do not touch #7"])
        self.assertIn("another message", self.type("send back #1: rename it\nplease don't queue #7"))
        self.source.held.remove("ai")
        self.assertEqual(self.queue(), "Queued r/7.")

    def test_a_go_beside_a_no_or_a_condition_is_never_saved(self):
        self.gate()
        for text in ("#1 accept it\nno, wait", "#1 accept it\nwait with that until CI is green", "don't do this yet\n#1 accept it", "#1 accept it\n#1 not now", "#1 accept it\n#1 no", "#1 accept it\n#1 not now, thanks", "wait\nsend back #1: rename it", "#1 accept it\n#7 do not split it"):
            with self.subTest(text):
                said = self.type(text)
                self.assertIn("No go was saved", said)
                self.assertNotIn("Run `", said)
                self.assertEqual(self.files(), [])
        self.assertEqual((self.type("queue #7 once r/no-cache is in"), self.files()), ("", []))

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
        click = question_guard.saved(engine, config(), "work_item", "r/7")
        with question_guard.using(engine, [click]):
            with self.assertRaisesRegex(ToolError, "used already"), question_guard.using(engine, [click]):
                self.fail("both act")

    def test_a_go_that_cant_be_written_says_so(self):
        with mock.patch("workshop.store.write_json", side_effect=PermissionError("read-only")):
            self.assertIn("can't be written: read-only", self.type("queue #7"))
        self.refuses()
        self.numbers["o/r", "8"], keep = OPEN, typed_go.keep
        with mock.patch.object(typed_go, "keep", side_effect=lambda *rest: keep(*rest) if rest[-1]["ref"] == "r/7" else self.fail_to_write()):
            said = self.type("queue #7\nqueue #8").splitlines()
        self.assertEqual((self.line(said[0]), len(said)), (["queue", "r/7"], 2))
        self.assertIn("Nothing was saved for r/8, as the go can't be written", said[1])  # the reply says which go counts

    def fail_to_write(self):
        raise PermissionError("read-only")

    def test_a_click_of_an_older_version_asks_for_a_new_one(self):
        self.gate()
        self.click(self.box(), "Accept it")
        [path] = self.files()
        click = json.loads(path.read_text(encoding="utf-8"))
        self.assertNotIn("source", click)
        path.write_text(json.dumps({key: value for key, value in click.items() if key not in ("transcript", "start")}), encoding="utf-8")
        said = self.run_main("approve", "1")[2]
        self.assertIn("The click there does not count, as it has no place in a transcript", said)
        self.assertIn("Open a question box", said)
        self.click(self.box(), "Accept it")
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


class Merged(test_without_me.TickMerges):
    """An approved, green PR #9 of DE-1, in a repo whose `without_me` has no table. The person typed the go in the Principal chat."""

    def setUp(self):
        super().setUp()
        self.tools.pr["reviewDecision"] = "APPROVED"
        self.prs = {"9": PULL}
        self.closing = {}
        self.tools.numbered = lambda slug, number: self.prs.get(number, {})
        self.tools.closing = lambda slug, number: self.closing.get(number, [])
        self.chat = (self.root / "lead").with_suffix(".jsonl")
        for patch in (mock.patch.object(typed_go, "github_repo", return_value="o/r"), mock.patch.object(acting, "sessions", return_value=[("lead", str(self.engine.store.root / "principal"))])):
            patch.start()
            self.addCleanup(patch.stop)

    def type(self, text="merge #9", table=None, origin=HUMAN):
        self.chat.touch()
        said = "\n".join(typed_go.heard(self.engine, self.cfg(table), {"prompt": text, "prompt_id": str(self.chat.stat().st_size), "transcript_path": str(self.chat)}))
        with self.chat.open("a", encoding="utf-8") as chat:
            chat.write(json.dumps(user(text, origin)) + "\n")
        return said

    def go(self, table=None, person=False, act=()):
        self.engine.person, said = person, []
        typed_go.merges(self.engine, self.cfg(table, act), URL, lambda **bound: said.append(merge(self.engine, self.cfg(table, act), URL, **bound)))
        return said[0]

    def refuses(self, why="allows no merge", table=None, **how):
        super().refuses(why, table, **how)
        self.assertEqual(self.engine.typed, {})

    def ticks(self, table=None):
        """Finishes the saved merge, as a tick does once its checks are back."""
        saved = self.engine.store.read(MERGING)
        self.engine.store.write(MERGING, {url: entry | {"since": -9e5} for url, entry in saved.items()})
        finish_merges(self.engine, self.cfg(table, ()))

    def waits(self):
        """Merges a draft on the go, so the merge waits for the checks that leaving draft starts."""
        self.tools.pr["isDraft"], self.tools.mark_ready = True, lambda *_: None
        self.type()
        self.assertIn("ready", self.go())
        self.tools.pr["isDraft"] = False

    def landed(self, merges=True):
        """Checks what merged, then clears it for the next case."""
        self.assertEqual(self.merged, [False] * merges)
        self.merged.clear()
        for name in (MERGING, BASES):
            self.engine.store.write(name, {})

    def test_a_go_merges_what_the_table_the_rating_and_the_key_files_leave_to_the_person(self):
        for what, labels, key in (("high risk", ("size-l", "risk-high"), ""), ("no rating", (), ""), ("a key file", ("size-s", "risk-low"), "it changes install.sh"), ("CI", ("size-s", "risk-low"), "it changes .github/workflows/ci.yml")):
            for table in (None, test_without_me.BOTH):
                with self.subTest(what, table=table), mock.patch.object(key_files, "held", return_value=key):
                    self.labels(*labels)
                    self.refuses("waits for you", table, act=("merge",))
                    self.assertIn(f"Run `workshop merge {URL}` now", self.type(text="yes, merge #9"))
                    self.go(table)
                    self.landed()
                    self.refuses(table=table, why="waits for you", act=("merge",))
        self.assertEqual({e["act"] for e in self.engine.store.history() if e["type"] == "go_ended"}, {"merge"})

    def test_every_other_hold_stays_at_once_and_in_a_later_tick(self):
        pr, ci, run, decision = self.tools.pr, self.tools.ci, self.run_, mock.Mock(ref="", url="", ask="Merge #9?", why_now=[], holds_up="", options=[])
        holds = {
            "a failed check": lambda: mock.patch.dict(ci[0], state="FAILURE"), "a missing check": lambda: mock.patch.object(self.tools, "required", ("ci", "e2e")),
            "changes requested": lambda: mock.patch.dict(pr, reviewDecision="CHANGES_REQUESTED"), "no approval": lambda: mock.patch.dict(pr, reviewDecision="REVIEW_REQUIRED"),
            "an open thread": lambda: mock.patch.object(self.tools, "open_threads", lambda url: 1), "a decision": lambda: mock.patch.object(asks, "holding", return_value=[decision]),
            "the second check": lambda: mock.patch.object(second_check, "refusal", return_value="its second check says not safe"),
            "security by hand": lambda: mock.patch("workshop.merging.passed_by_hand", return_value=[run]),
            "an unfinished run": lambda: mock.patch.object(self.engine.store, "all", return_value=[replace(run, stands="stop")]),
        }
        for what, hold in holds.items():
            with self.subTest(what):
                self.type()
                with hold():
                    try:
                        said = self.go()
                    except ToolError:
                        said = ""
                    self.assertFalse(self.merged or said.startswith("Merged"), said)
                    self.engine.store.write(MERGING, {})
                self.waits()
                with hold():
                    self.ticks()
                self.assertEqual(self.merged, [])
                self.engine.store.write(MERGING, {})
        self.waits()
        self.ticks()
        self.assertEqual(self.merged, [False])

    def test_each_layer_below_needs_its_own_go_or_the_table(self):
        lower = "https://github.com/o/r/pull/8"
        self.stack(lower)
        self.prs["8"] = PULL | {"url": lower}
        self.tools.closes = lambda url: {"8": ["size-s", "risk-high"]}
        self.type()
        self.refuses()
        self.refuses("8, which is S-high", test_without_me.BOTH, act=("merge",))
        self.type("merge #8")
        self.go()
        self.assertEqual(self.merged, [False])

    def test_a_new_commit_ends_a_go_and_an_update_of_workshops_does_not(self):
        base = {"behind": 0, "base": "b1", "branch": "main", "mergeable": "MERGEABLE"}
        for what, made, forged, merges in (("a push", None, (), False), ("workshop's update", [["a1", "b1"]], (), True), ("a merge of main by another", [], (), False), ("a conflict fix", [["a1", "b1"]], ("a2",), False)):
            for later in (False, True):
                with self.subTest(what, later=later), mock.patch.object(self.tools, "against_base", lambda *_: base):
                    self.tools.ci_head = "a1"
                    self.waits() if later else self.type()
                    self.tools.ci_head, self.tools.forged = "a2", forged
                    self.tools.parented = {"a2": ["a0"] if made is None else ["a1", "b1"]}
                    self.engine.store.write(UPDATES, {URL: made or []})
                    if later:
                        self.ticks()
                    elif merges:
                        self.go()
                        self.ticks()  # the go is for the commit before the update, so the merge waits first
                    else:
                        self.refuses("has a new commit.*question box")
                    self.landed(merges)

    def test_a_merge_go_needs_its_proof_too(self):
        self.assertIn("is saved", self.type(origin=None))
        self.refuses("doesn't show that a person typed it")
        self.type()
        self.go()
        self.landed()

    def test_a_new_rating_ends_a_go_whose_merge_waits(self):
        self.waits()
        self.labels("size-l", "risk-high")
        self.ticks()
        self.landed(False)

    def test_a_new_title_or_rating_and_a_no_end_a_merge_go(self):
        for change in (lambda: self.prs.update({"9": PULL | {"title": "Drop it all"}}), lambda: self.labels("size-l", "risk-high"), lambda: self.type("don't merge #9"), lambda: self.type("no repo/DE-1")):
            self.type()
            change()
            self.refuses()

    def test_a_merge_with_a_condition_is_never_saved_whatever_holds_the_word(self):
        for text in ("once my-app/no-cache is in, merge #9", "after https://github.com/o/skip-list/pull/4 merges, merge #9", "wait/hold, merge #9", "once CI is green, merge #9"):
            with self.subTest(text):
                self.assertNotIn("is saved", self.type(text))
                self.refuses()

    def test_a_merge_beside_a_line_of_talk_is_never_saved(self):
        """10 is open, 99 is unknown and no run waits at a gate."""
        self.prs["10"] = PULL | {"url": "https://github.com/o/r/pull/10"}
        self.tools.closes = lambda url: {}
        for item in ("#9", "#10", "#99", "repo/9", "repo/DE-1"):
            for words in ("needs a green CI first", "only once #8 is in", "has to go in first"):
                for goes in (["merge #9"], ["merge #9", "merge #10"]):
                    for at in range(len(goes) + 1):
                        with self.subTest(text := "\n".join([*goes[:at], f"{item} {words}", *goes[at:]])):
                            self.assertIn("No go of the message was saved", self.type(text))
                            self.refuses()

    def test_a_go_lifts_an_earlier_cancel_and_a_later_cancel_ends_it(self):
        self.engine.store.write(CANCELLED, {URL: "you cancelled it"})
        self.type()
        with mock.patch.object(self.tools, "open_threads", lambda url: 1), self.assertRaises(ToolError):
            self.go()
        self.assertEqual(self.engine.store.read(CANCELLED), {URL: "you cancelled it"})
        self.waits()
        self.type()
        cancel(self.engine, self.cfg(None), URL)
        self.refuses()
        self.type()
        self.go()
        self.assertEqual((self.merged, self.engine.store.read(CANCELLED)), ([False], {}))

    def held(self):
        """The two holds that a full go of the person passes."""
        decision = mock.Mock(ref="", url="", ask="Merge #9?", why_now=[], holds_up="", options=[])
        return mock.patch.object(asks, "holding", return_value=[decision]), mock.patch("workshop.merging.passed_by_hand", return_value=[self.run_])

    def test_a_go_on_a_saved_merge_keeps_every_hold_however_the_merge_began(self):
        lower = "https://github.com/o/r/pull/8"
        began = {"M": {}, "a finished run": {"run": "repo/DE-1"}, "the Principal": {"no_go": True}, "a conflict fix": {"fixing": "conflict-9", "fixed": "a1"}}
        self.prs["8"] = PULL | {"url": lower}
        self.tools.closes = lambda url: {"8": ["size-s", "risk-high"]}
        for stacked in (False, True):
            if stacked:
                self.stack(lower)
            for what, entry in began.items():
                for hold in (*self.held(), None):
                    with self.subTest(what, stacked=stacked, hold=hold and hold.attribute):
                        self.engine.store.write(MERGING, {URL: test_without_me.WAITS | {"ready": True, "since": -9e5} | entry})
                        self.type("merge #8, merge #9" if stacked else "merge #9")
                        if hold:
                            with hold, contextlib.suppress(ToolError):
                                self.go()
                            self.assertTrue(all(one["no_go"] for one in self.engine.store.read(MERGING).values()))
                        else:
                            self.go()
                        self.landed(not hold)

    def test_a_go_for_a_layer_below_leaves_the_saved_merge_above_as_it_was(self):
        lower = "https://github.com/o/r/pull/8"
        self.stack(lower)
        self.prs["8"] = PULL | {"url": lower}
        self.tools.closes = lambda url: {"8": ["size-s", "risk-high"]}
        entry = test_without_me.WAITS | {"ready": True, "since": -9e5, "fixing": "conflict-9", "fixed": "a1"}
        for hold in self.held():
            self.engine.store.write(MERGING, {URL: entry})
            self.type("merge #8", test_without_me.BOTH)
            with hold, contextlib.suppress(ToolError):
                self.go(test_without_me.BOTH, act=("merge",))
            self.assertEqual({key: value for key, value in self.engine.store.read(MERGING)[URL].items() if key != "aside"}, entry)
            self.landed(False)

    def test_a_go_for_a_layer_below_is_used_only_where_the_merge_goes_in_or_holds_it(self):
        lower, table = "https://github.com/o/r/pull/8", test_without_me.BOTH
        self.stack(lower)
        self.prs["8"] = PULL | {"url": lower}
        self.tools.closes = lambda url: {"8": ["size-s", "risk-high"]}
        waits = test_without_me.WAITS | {"no_go": True, "branch": "layer1", "target": {"base": "layer1", "onto": "main", "below": [lower]}, "since": self.engine.clock()}
        for what, entry in (("no go", waits), ("an older go", waits | {"typed": {"o/r#8": {"head": "a0", "title": "A change", "cell": "S-high"}}}), ("a go by M", {key: value for key, value in waits.items() if key != "no_go"})):
            with self.subTest(what):
                self.engine.store.write(MERGING, {URL: entry})
                self.type("merge #8", table)
                with self.assertRaisesRegex(ToolError, f"doesn't hold the typed go for `workshop merge {lower}`"):
                    self.go(table, act=("merge",))
                self.assertTrue(question_guard.kept(self.engine, "merge", "o/r#8"))
                self.assertEqual((self.merged, self.engine.store.read(MERGING)), ([], {URL: entry}))
        self.engine.store.write(MERGING, {URL: entry | {"ready": True, "since": -9e5, "run": "repo/DE-1"}})  # one that a run lists stays saved after its merge
        self.go(table, act=("merge",))
        self.assertIn(URL, self.engine.store.read(MERGING))
        self.assertEqual(self.merged, [True])
        self.assertEqual(question_guard.kept(self.engine, "merge", "o/r#8"), {})

    def test_m_pressed_after_a_typed_go_is_a_full_go(self):
        self.waits()
        self.go(person=True)
        self.engine.person = False
        with self.held()[0]:
            self.ticks()
        self.assertEqual(self.merged, [True])

    def test_a_number_is_a_pr_or_a_work_item_with_one_open_pr(self):
        second = PULL | {"url": "https://github.com/o/r/pull/10"}
        self.prs |= {"10": second, "11": PULL | {"open": False}, "12": OPEN, "13": OPEN, "14": OPEN}
        self.closing |= {"12": [URL], "13": [URL, second["url"]]}
        for text in ("merge #12", "merge repo/DE-1", "MERGE repo#9"):
            self.assertIn(f"workshop merge {URL}", self.type(text))
        self.tools.closes = mock.Mock(side_effect=ToolError("its author has no part in the repo."))
        self.closing["15"], self.prs["15"] = [second["url"]], OPEN
        self.assertRegex(self.type("merge #15"), "Nothing was saved.*no part in the repo.*types its own number")
        self.assertIn(f"workshop merge {second['url']}", self.type("merge #10"))
        self.assertEqual(question_guard.kept(self.engine, "merge", "o/r#10")["rated"], "unread")  # never as a PR with no rating
        for text, why in (("merge repo#11", "is closed"), ("merge #13", "has 2 open PRs"), ("merge #14", "has 0 open PRs"), ("merge #9?", "^$"), ("merge #9 once CI is green", "^$")):
            self.assertRegex(self.type(text), why)


class Hub(test_tick_merge_calls.GitHub):
    """GitHub as `gh` answers for it, with two repos. PRs 9 and 10 are in o/r, and `issues` has the open issues of each repo. A repo in `shut` can't be read. `authors` has what part the author of a PR has where it isn't `author`, and `closed` the work items a PR says it closes."""

    def __init__(self):
        super().__init__()
        self.open, self.linked, self.shut, self.author = {("o/r", "7"), ("o/s", "8"), ("o/r", "30"), ("o/s", "30")}, {}, (), "OWNER"
        self.authors, self.closed = {}, {}
        for pr in self.prs.values():
            pr["draft"] = False

    def graphql(self, argv):
        if "closingIssuesReferences" in " ".join(argv):
            number = next(pair for pair in argv if pair.startswith("url=")).rsplit("/", 1)[-1]
            nodes = [{"number": int(key), "repository": {"nameWithOwner": slug}, "labels": {"nodes": []}} for slug, key in self.closed.get(number, ())]
            return {"resource": {"authorAssociation": self.authors.get(number, self.author), "baseRepository": {"nameWithOwner": "o/r"}, "closingIssuesReferences": {"totalCount": len(nodes), "nodes": nodes}}}
        return super().graphql(argv)

    def api(self, path):
        found = super().api(path)
        if path.endswith("/stacks/1"):
            return {"pull_requests": [layer | {"head": {"sha": self.prs[str(layer["number"])]["head"]}} for layer in found["pull_requests"]]}
        return found | {"parents": [{"sha": "h0"}]} if re.search(r"/commits/\w+$", path) else found

    def answer(self, argv):
        path = " ".join(argv)
        if any(slug in path for slug in self.shut):
            raise ToolError("gh: Not Found (HTTP 404)")
        if found := re.fullmatch(r"repos/(o/\w)(?:/issues/(\d+))?", argv[2]):
            slug, number = found.groups()
            if number is None:
                return {"full_name": slug}
            if slug == "o/r" and number in self.prs:
                link = f"https://github.com/o/r/pull/{number}"
                return {"state": "open" if self.prs[number]["state"] == "OPEN" else "closed", "title": "A change", "html_url": link, "pull_request": {"html_url": link}}
            if (slug, number) not in self.open:
                raise ToolError("gh: Not Found (HTTP 404)")
            return {"state": "open", "title": "Fix it", "html_url": f"https://github.com/{slug}/issues/{number}"}
        if argv[1:3] == ("issue", "view"):
            return {"closedByPullRequestsReferences": [{"url": f"https://github.com/o/r/pull/{number}"} for number in self.linked.get(argv[3], ())]}
        return self.run(*argv) if argv[2] in ("merge", "ready") else self.json(*argv)

    def __call__(self, argv, *_, **__):
        try:
            said = self.answer(argv)
        except ToolError as refused:
            return subprocess.CompletedProcess(argv, 1, "", str(refused))
        return subprocess.CompletedProcess(argv, 0, said if isinstance(said, str) else json.dumps(said), "")


class CommandLine(Typed):
    """From the words to the merge through the command line, with a stand-in for `gh`. No repo has a checkout, so the fetch of its branches is left out."""

    def setUp(self):
        super().setUp()
        self.hub = Hub()
        real = shell.bounded
        for patch in (cli_patch("github_repo", side_effect=lambda path: f"o/{path.name}"), mock.patch.object(Tools, "numbered", NUMBERED), mock.patch.object(shell, "bounded", side_effect=lambda argv, *rest, **how: (self.hub if argv[0] == "gh" else real)(argv, *rest, **how)), mock.patch.object(Tools, "look_alikes")):
            patch.start()
            self.addCleanup(patch.stop)
        self.repos("r", "s")


class Whole(CommandLine):
    def test_a_typed_go_merges_through_the_command_line(self):
        self.hub.linked = {"7": ["9"]}
        for text in ("merge #9", "Yes, merge r/9", "merge #7"):
            with self.subTest(text):
                self.assertIn("waits for you", self.run_main("merge", URL)[2])
                line = self.line(self.type(text))
                self.assertEqual(line, ["merge", URL])
                code, out, err = self.run_main(*line)
                self.assertEqual((code, self.hub.merged), (0, [URL]), out + err)
                self.assertIn(("merge", text, "typed"), [(e["act"], e["words"], e["source"]) for e in self.ended()])
                self.hub.prs["9"]["state"] = "OPEN"
                self.hub.merged.clear()
                for name in (MERGING, BASES):
                    self.store.write(name, {})
        self.hub.prs["9"]["state"] = "MERGED"
        self.assertIn("is closed", self.type("merge r#9"))

    def test_a_pr_of_a_stranger_merges_by_its_own_number_alone(self):
        self.hub.linked, self.hub.author = {"7": ["9"]}, "NONE"
        self.assertIn("its author has no part in the repo", self.type("merge #7"))
        self.assertEqual(self.files(), [])
        code, out, err = self.run_main(*self.line(self.type("merge #9")))
        self.assertEqual((code, self.hub.merged), (0, [URL]), out + err)

    def test_what_a_go_covers_and_what_ends_it_hold_through_the_command_line(self):
        pr = self.hub.prs["9"]
        self.type("merge #9")
        pr["head"] = "h11"
        self.assertIn("it has a new commit", self.run_main("merge", URL)[2])
        self.hub.stack = [10, 9]
        self.type("merge #9")
        self.assertIn("waits for you", self.run_main("merge", URL)[2])
        self.hub.stack = []
        pr["threads"] = 1
        self.assertIn("open thread", " ".join(self.run_main("merge", URL)[1:]))
        self.assertEqual(self.hub.merged, [])
        pr |= {"threads": 0, "files": [".github/workflows/ci.yml", "install.sh"]}
        code, out, err = self.run_main("merge", URL)
        self.assertEqual((code, self.hub.merged), (0, [URL]), out + err)

    def test_a_number_is_looked_up_in_each_repo(self):
        self.assertEqual(self.line(self.type("queue #7")), ["queue", "r/7"])
        self.assertEqual(self.line(self.type("queue #8")), ["queue", "s/8"])
        self.assertIn("#30 fits r and s", self.type("queue #30"))
        self.assertIn("in any repo", self.type("queue #99"))
        self.hub.shut = ("o/s",)
        self.assertIn("s can't be read", self.type("queue #7"))
        self.assertEqual(self.line(self.type("queue r#7")), ["queue", "r/7"])


class Stranger(CommandLine):
    """PR 9 is from an author with no part in the repo and says it closes 7. An open decision is what makes the holds ask what it closes."""

    def setUp(self):
        super().setUp()
        self.hub.authors, self.hub.closed = {"9": "NONE"}, {"9": [("o/r", "7")]}
        self.hub.prs["9"]["author"] = "app/dependabot"

    def decision(self, names="r/1"):
        card = {"ask": "Is it safe?", "why_now": ["It is new."], "options": [[1, "Yes"], [2, "No"]], "picked": 1, "why": "", "holds_up": names}
        self.store.write(asks.STATE, self.store.read(asks.STATE) | {"rows": {"lead|1|now": {"number": 900, "since": "2026-11-01T10:00:00Z", "card": card}} if names else {}})

    def run_merge(self, url=URL):
        code, out, err = self.run_main("merge", url)
        return code, " ".join(f"{out} {err}".split())

    def merges(self):
        code, said = self.run_merge()
        self.assertEqual((code, self.hub.merged), (0, [URL]), said)
        self.clear()

    def refuses(self, why):
        code, said = self.run_merge()
        self.assertEqual((code, self.hub.merged), (1, []), said)
        self.assertRegex(said, why)

    def clear(self):
        self.hub.merged.clear()
        for pr in self.hub.prs.values():
            pr |= {"state": "OPEN", "draft": False}
        for name in (MERGING, BASES):
            self.store.write(name, {})
        for path in self.files():
            path.unlink()

    def waits(self):
        """A merge on the go that waits for the checks that leaving draft starts."""
        self.hub.prs["9"]["draft"] = True
        self.type("merge #9")
        code, said = self.run_merge()
        self.assertEqual((code, self.hub.merged, [*self.store.read(MERGING)]), (0, [], [URL]), said)

    def ticks(self):
        engine = self.engine()
        engine.tools = Tools()
        self.store.write(MERGING, {url: entry | {"since": engine.clock() - 1e3} for url, entry in self.store.read(MERGING).items()})
        with contextlib.redirect_stdout(io.StringIO()):
            finish_merges(engine, config())

    def test_a_decision_about_something_else_stops_no_typed_go(self):
        self.decision()
        for part in ("NONE", "CONTRIBUTOR"):
            for author in ("app/dependabot", "them"):
                with self.subTest(part=part, author=author):
                    self.hub.authors["9"], self.hub.prs["9"]["author"] = part, author
                    self.type("merge #9")
                    self.merges()

    def test_a_gate_about_something_else_stops_no_typed_go(self):
        self.gate()
        self.type("merge #9")
        self.merges()

    def test_the_work_items_it_says_it_closes_count_for_nothing(self):
        for closed, names in (([("o/r", "7")], "r/7"), ([("o/r", "7")], "#7"), ([("o/s", "8")], "s/8"), ([("o/s", "8")], "#8")):
            with self.subTest(names):
                self.hub.closed["9"] = closed
                self.decision(names)
                self.type("merge #9")
                self.merges()

    def test_a_decision_that_names_the_pr_stops_it_with_its_own_reason(self):
        for names in ("#9", URL):
            with self.subTest(names):
                self.decision(names)
                self.type("merge #9")
                self.refuses("an open decision names it: Is it safe")
        self.decision()
        self.merges()

    def test_checks_and_threads_still_stop_it(self):
        self.decision()
        for field, bad, good, why in (("checks", {"ci": "FAILURE"}, {"ci": "SUCCESS"}, "failed"), ("checks", {}, {"ci": "SUCCESS"}, "pending|not started"), ("threads", 1, 0, "open thread")):
            with self.subTest(why):
                self.type("merge #9")
                self.hub.prs["9"][field] = bad
                self.refuses(why)
                self.hub.prs["9"][field] = good
        self.merges()

    def test_with_no_go_that_a_person_typed_it_is_refused_as_before(self):
        self.decision()
        self.refuses("waits for you: repos.r.without_me allows no merge")
        self.heard("merge #9")
        self.write(user("merge #9", None))
        self.refuses("waits for you: repos.r.without_me allows no merge.*does not count")
        self.repos("r", more="without_me = {merge = ['S-low']}\n")
        self.refuses("waits for you")

    def test_a_go_on_a_work_item_still_needs_a_part_in_the_repo(self):
        self.decision()
        self.hub.linked, self.hub.authors["9"] = {"7": ["9"]}, "OWNER"
        self.type("merge #7")
        self.assertEqual(len(self.files()), 1)
        self.hub.authors["9"] = "NONE"
        self.refuses("its title, size or risk has changed since")
        self.clear()
        self.assertRegex(self.type("merge #7"), "no part in the repo.*types its own number")
        self.assertEqual(self.files(), [])

    def test_the_work_items_of_an_author_with_a_part_still_count(self):
        self.hub.authors["9"] = "MEMBER"
        self.decision("r/7")
        self.type("merge #9")
        self.refuses("an open decision names it")
        self.hub.closed["9"] = [("o/s", "8")]
        self.clear()
        self.decision()
        self.type("merge #9")
        self.refuses("can't read every work item it closes")

    def test_a_read_that_fails_still_stops_it(self):
        self.decision()
        self.hub.authors["9"] = None
        self.type("merge #9")
        self.refuses("GitHub doesn't say whether its author has a part in the repo")
        self.hub.authors["9"] = "NONE"
        self.type("merge #9")
        real = Tools.closes
        for failed in (ToolError("gh: Forbidden (HTTP 403)"), shell.Offline("no network")):
            with self.subTest(str(failed)), mock.patch.object(merging, "shared_hold", wraps=merging.shared_hold) as hold:
                def closes(tools, url):
                    if hold.called:  # so the rating reads as it did when the go was saved
                        raise failed
                    return real(tools, url)
                with mock.patch.object(Tools, "closes", closes):
                    self.refuses(re.escape(str(failed)))
        self.merges()

    def test_a_decision_that_opens_while_the_merge_waits(self):
        for names, held in (("r/1", False), ("r/7", False), ("#9", True)):
            with self.subTest(names):
                self.decision("")
                self.waits()
                self.decision(names)
                self.ticks()
                self.assertEqual(self.hub.merged, [] if held else [URL])
                self.assertEqual([e for e in self.store.history() if e["type"] == "check_failed" and "finishing" in e["reason"]], [])
                if held:
                    self.assertIn(URL, self.store.read(MERGING))
                    self.decision("")
                    self.ticks()
                    self.assertEqual(self.hub.merged, [URL])
                self.clear()

    def test_a_merge_an_older_version_saved_on_a_typed_go_still_goes_in(self):
        self.decision()
        go = {"o/r#9": {"head": "h9", "title": "A change", "cell": "unread"}}
        self.store.write(MERGING, {URL: {"approved": "h9", "from": "h9", "base": "b1", "branch": "main", "checks": ["ci"], "since": 0, "rounds": 0, "run": "", "ready": True, "target": {"base": "main", "onto": "main", "below": []}, "no_go": True, "typed": go}})
        self.ticks()
        self.assertEqual(self.hub.merged, [URL])

    def test_each_layer_of_a_stack_needs_its_own_go(self):
        self.decision()
        self.hub.authors["10"], self.hub.stack = "NONE", [10, 9]
        self.type("merge #9")
        self.refuses("waits for you")
        self.type("merge #10")
        self.merges()

    def test_the_number_of_its_decision_works_as_its_own_does(self):
        test_asks.Listed.pr(self, head="h9")
        self.decision()
        number = next(one["number"] for one in self.listed() if one["kind"] == "merge")
        self.assertEqual(self.line(self.type(f"merge {number}")), ["merge", URL])
        self.merges()

    def test_the_tick_takes_no_typed_go_for_its_own_merge(self):
        self.decision()
        engine = self.engine()
        engine.tools, engine.typed = Tools(), {"o/r#9": {}}
        self.assertEqual(merging.shared_hold(engine, config(), URL), "")
        with self.assertRaisesRegex(ToolError, "no part in the repo"):
            merging.shared_hold(engine, config(), URL, tick=True)

    def test_no_pr_of_a_stranger_merges_without_a_typed_go_for_it(self):
        """A rule that always holds, on states made from a fixed seed. A go with no hold in its way merges it, at once or in the tick."""
        made, merged = random.Random(1755), 0
        for turn in range(60):
            part, go, names, draft, table = made.choice(("NONE", "CONTRIBUTOR", "FIRST_TIME_CONTRIBUTOR", None)), made.choice(("typed", "typed", "none", "unproven", "other")), made.choice(("", "r/1", "r/7", "#9", URL)), made.random() < 0.5, made.random() < 0.5
            with self.subTest(turn=turn, part=part, go=go, names=names, draft=draft, table=table):
                self.repos("r", "s", more="without_me = {merge = ['S-low']}\n" if table else "")
                self.hub.authors["9"], self.hub.prs["9"]["draft"] = part, draft
                self.decision(names)
                if go == "unproven":
                    self.heard("merge #9")
                    self.write(user("merge #9", None))
                elif go != "none":
                    self.type("merge #9" if go == "typed" else "merge #10")
                self.run_merge()
                if go != "typed" and made.random() < 0.5:  # one that an earlier version saved with no go
                    self.store.write(MERGING, {URL: {"approved": "h9", "from": "h9", "base": "b1", "branch": "main", "checks": ["ci"], "since": 0, "rounds": 0, "run": "", "ready": True, "no_go": True}})
                self.ticks()
                clear = go == "typed" and names not in ("#9", URL) and (part or not names)
                self.assertEqual(self.hub.merged, [URL] if clear else [])
                merged += bool(clear)
            self.clear()
        self.assertGreater(merged, 5)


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
        """Rules that always hold, on made-up runs of the hook, lines of the transcript, refusals and commands."""
        rolls = random.Random(16)
        saved = proven = used = False
        seen = 0
        for step in range(400):
            act = rolls.choice(("say", "again", "prove", "schedule", "no", "a machine says no", "queue", "queue"))
            if act == "say":
                self.turn += 1
                self.assertIn("is saved", self.heard("queue #7"))
                saved, proven, used = True, saved and proven and not used, False  # one that still counts stays
            elif act == "again" and self.turn:
                self.heard("queue #7")
                saved = saved or not used
            elif act == "prove":
                self.write(rolls.choice((user, mid_turn))("queue #7"))
                proven = saved
            elif act == "schedule":
                self.write(user("queue #7", None))
            elif act == "no":
                self.assertEqual(self.heard("no #7"), "")
                self.write(user("no #7"))
                saved = proven = False
            elif act == "a machine says no":
                self.write(user("no #7, stop", {"kind": "task-notification"}))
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
