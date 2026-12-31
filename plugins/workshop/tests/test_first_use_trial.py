"""The trial of a lighter first-use hook in the Principal chat: features/first_use_trial.md."""

import isolation  # noqa: F401
import contextlib
import io
import itertools
import json
import random
import subprocess
import sys
import unittest
from datetime import UTC, datetime
from pathlib import Path
from unittest import mock

from test_acting_commands import typed  # noqa: E402
from test_command_help import ACTS, snapshot  # noqa: E402
from test_first_use import STOPPED, FirstUse  # noqa: E402
from test_principal_work_items import opened  # noqa: E402
from workshop import stats, transcripts  # noqa: E402
from workshop.__main__ import help_text  # noqa: E402
from workshop.command_list import OLD_NAMES  # noqa: E402
from workshop.features import first_use, first_use_trial  # noqa: E402
from workshop.store import Store  # noqa: E402

PLUGIN = Path(__file__).resolve().parents[1]
STOPS = [*OLD_NAMES, *"answer apply-edit approve override published resume retry merge merge-listed merge-soon merge-wait decide send-to rethink drop tidy rerequest finish cause update reset-auto lead digest send-past upload-dashboards outcome-look prove figure fill-spend".split()]
REFUSED = ("workshop retry r/5; gh issue edit 1 --add-label ai", "herdr pane send-keys Principal Enter; workshop retry r/5", "workshop doctor; workshop retry r/5", "cd /w && workshop retry r/5 > out")
BOUNDARY = {"type": "system", "subtype": "compact_boundary"}


def line(kind, at, content, **more):
    return {"type": kind, "timestamp": datetime.fromtimestamp(1_790_000_000 + at, UTC).isoformat(), "message": {"content": content}} | more


def reply(at, id_, fresh, read=0, *calls, **more):
    """One reply of the model, with a Bash call for each `(id, command)`."""
    made = line("assistant", at, [{"type": "tool_use", "id": call, "name": "Bash", "input": {"command": command}} for call, command in calls], **more)
    made["message"] |= {"id": id_, "model": "claude-opus-5-6", "usage": {"input_tokens": fresh, "cache_read_input_tokens": read}}
    return made


def said(id_, text, at, error=True):
    return line("user", at, [{"type": "tool_result", "tool_use_id": id_, "content": text, "is_error": error}])


class Trial(unittest.TestCase):
    setUp_first, save, hook = FirstUse.setUp, FirstUse.save, FirstUse.hook

    def setUp(self):
        self.setUp_first()
        self.turn(True)

    def turn(self, on):
        (self.home / "config.toml").write_text(f'[principal]\nfirst_use_trial = {str(on).lower()}\n[repos.r]\npath = "/r"\n', encoding="utf-8")

    def start(self, source="startup", session="s1"):
        with mock.patch.dict("os.environ", {"CLAUDE_ENV_FILE": str(self.home / "env")}):
            code, err = self.hook("label-check", session_id=session, source=source, transcript_path=str(self.home / f"{session}.jsonl"))
        self.assertEqual(code, 0)
        return err

    def guard(self, command, session="s1", **fields):
        with contextlib.redirect_stdout(io.StringIO()) as out:
            code, err = self.hook("acting-guard", "lead", session_id=session, tool_input={"command": command}, cwd="/start", **fields)
        return code, err, out.getvalue()

    def lighter(self):
        """A `lighter` stretch, as the one after a logged `today`."""
        Store(self.root).note("workshop", "lead", "principal_stretch", version="today", **dict.fromkeys(first_use_trial.FIGURES, 0))
        self.start()

    def write(self, *lines, session="s1"):
        with (self.home / f"{session}.jsonl").open("a", encoding="utf-8") as out:
            out.write("".join(json.dumps(one) + "\n" for one in lines))

    def logged(self):
        return [one for one in Store(self.root).history() if one["type"] == "principal_stretch"]

    def version(self, session="s1"):
        return Store(self.root).read("first-use-trial.json")[session]["version"]

    def test_the_stretches_take_turns_and_a_resume_keeps_its_own(self):
        seen = []
        for at, (source, session) in enumerate((("startup", "s1"), ("compact", "s1"), ("compact", "s1"), ("clear", "s2"))):
            self.start(source, session)
            seen.append(self.version(session))
            self.start("resume", session)
            self.assertEqual(self.version(session), seen[-1])
            self.write(reply(at, f"m{at}", 1), session=session)
        self.assertEqual(seen, ["today", "lighter", "today", "lighter"])
        self.assertEqual([one["version"] for one in self.logged()], seen[:3])

    def test_each_command_is_stopped_or_run_as_its_version_says(self):
        for version, ready, stops in (("today", self.start, STOPPED), ("lighter", self.lighter, STOPS)):
            ready()
            for at, name in enumerate(STOPPED):
                with self.subTest(name, version=version):
                    code, err, out = self.guard(typed(name), agent_id=f"{version}{at}")
                    self.assertEqual((code, bool(out)), (2 if name in stops else 0, name not in stops), err)
                    self.assertIn(help_text(name), err if name in stops else json.loads(out)["hookSpecificOutput"]["additionalContext"])
                    self.assertNotIn("Undo: None", out)
                    self.assertEqual(self.guard(typed(name), agent_id=f"{version}{at}"), (0, "", ""))

    def test_what_lighter_adds_and_when_it_stops_instead(self):
        self.lighter()
        added = json.loads(self.guard("workshop hold r/5")[2])["hookSpecificOutput"]["additionalContext"]
        self.assertIn('r/5 is at `qa` and is stopped. Why: "qa failed".', added)
        self.assertNotRegex(added.partition("Usage:")[0], r"(?i)not run|send|again")
        for at, (command, stops) in enumerate((
            ("workshop start r 5 --restart", True), ("workshop start r 5", False), ("workshop start r $k", True), ("workshop decisions no 2", True), ("workshop decisions go 2", False),
            ("workshop reconcile skip 2", True), ("workshop reconcile apply 2", False), ("workshop follow-ups skip 2", True), ("workshop follow-ups file 2", False),
            ("echo 5 | xargs workshop start r", True), ("echo r/5 | xargs workshop hold", False), ('workshop hold r/5 "it', True),
        )):
            with self.subTest(command):
                self.assertEqual(self.guard(command, agent_id=f"a{at}")[0], 2 if stops else 0)
        code, err, out = self.guard("workshop note r/5 x; workshop drop r/5")
        self.assertEqual((code, out, help_text("note") in err, help_text("drop") in err), (2, "", True, True))
        with mock.patch.object(first_use, "MOST_ADDED", 100):
            self.assertEqual(self.guard("workshop queue r/5")[0], 2)

    def test_no_output_of_lighter_decides_on_a_permission(self):
        self.lighter()
        made = random.Random(1728)
        for at in range(100):
            command = " && ".join(typed(made.choice(STOPPED)) for _ in range(made.randrange(1, 4)))
            out = self.guard(command, agent_id=f"a{at}")[2]
            with self.subTest(command):
                self.assertNotIn("permissionDecision", out)
                if out:
                    self.assertEqual(set(json.loads(out)["hookSpecificOutput"]), {"hookEventName", "additionalContext"})

    def test_a_refused_call_is_refused_alike_in_both_versions(self):
        made, found = random.Random(1728), []
        calls = [*REFUSED, *(f"{made.choice(REFUSED)}; {typed(made.choice(STOPPED))}" for _ in range(40))]
        for ready in (self.start, self.lighter):
            ready()
            found.append([self.guard(command) for command in calls])
        self.assertEqual((self.version(), found[0]), ("lighter", found[1]))
        self.assertEqual({code for code, _, _ in found[0]}, {2})

    def test_the_principal_has_the_same_deny_rules_with_the_trial_on_and_off(self):
        found = []
        for on in (True, False):
            self.turn(on)
            homes = []
            files, _ = opened(lambda tools, home, homes=homes: homes.append(home) or tools.open_principal(home))
            top, chats = str(homes[0].parent), transcripts.transcripts(homes[0]).name  # each opening has a throwaway folder of its own
            found.append([[rule.replace(top, "").replace(chats, "") for rule in one["permissions"]["deny"]] for one in files])
        self.assertTrue(all(found[0]))
        self.assertEqual(found[0], found[1])

    def test_off_the_hook_answers_and_writes_as_the_old_one_did(self):
        def old(event):
            """The old `first_use.message`."""
            command, session = event["tool_input"]["command"], event["session_id"]
            calls = [words for words in first_use._calls(command) if first_use._acts(words)] if "workshop" in command else []
            new = {words[0]: mark for words in calls if not (mark := first_use._shown(session) / f"{words[0]}.").exists()}
            if not new:
                return ""
            texts = {name: help_text(name) for name in new}
            first_use._shown(session).mkdir(parents=True, exist_ok=True)
            for mark in new.values():
                mark.touch()
            store = Store(self.root, make=False)
            refs = dict.fromkeys(ref for words in calls if words[0] in new for ref in first_use._named(store, words, texts[words[0]].partition("\n")[0], event))
            states = [first_use._state(store, ref) for ref in refs] or ["The state of the run is unknown, as workshop finds none for this call."]
            return "\n\n".join([first_use.OPENING, *texts.values(), "\n".join(states)])

        def marks(session):
            return {name.replace(session, "") for name in snapshot(self.root) if session in name}

        self.turn(False)
        self.start("compact")
        made = random.Random(1728)
        parts = [*(typed(name) for name in ACTS), "workshop status", "ls", 'echo "workshop', "workshop retry r/5 --help", "xargs workshop start r < keys"]
        for at in range(200):
            command = "; ".join(made.choice(parts) for _ in range(made.randrange(1, 4)))
            with self.subTest(command):
                event = {"session_id": f"new{at}x", "tool_input": {"command": command}, "cwd": "/start"}
                new = first_use.message(event, {"principal": {"first_use_trial": False}})
                self.assertEqual((type(new), new), (str, old(event | {"session_id": f"old{at}x"})))
                self.assertEqual(marks(f"new{at}x"), marks(f"old{at}x"))
        self.assertEqual((self.logged(), (self.root / "first-use-trial.json").exists()), ([], False))

    def test_the_end_of_a_stretch_logs_each_figure_and_no_text(self):
        self.start()
        drop, stopped = "workshop drop r/5 XYZZY", f"PreToolUse:Bash hook error: [command hook 1]: {first_use.OPENING}"
        self.write(
            line("user", 0, "XYZZY"),
            reply(60, "m1", 10, 100, ("a", drop)),
            said("a", stopped, 61),
            reply(62, "m2", 20, 200, ("b", drop), ("c", "rm x"), ("d", "cat x"), ("e", "workshop note 5 x --stop")),
            said("b", "XYZZY", 63, error=False),
            said("c", "Permission to use Bash with command rm x has been denied.", 64),
            said("d", "PreToolUse:Bash hook error: [sh gate.sh]: no XYZZY", 65),
            said("e", "XYZZY", 66, error=False),
            {"type": "api-request-blob", "message": {"content": [{"type": "tool_use", "id": "z", "name": "Bash", "input": {"command": drop}}]}},
            reply(70, "sub", 9999, 9999, ("y", drop), isSidechain=True),
            reply(600, "m3", 30, 300),
            reply(600, "m3", 40, 400),
        )
        self.start("compact")
        self.start("compact")
        [found] = self.logged()
        self.assertEqual({name: found[name] for name in ("version", *first_use_trial.FIGURES)}, {"version": "today", "minutes": 10.0, "calls": 5, "stopped": 1, "tokens_start": 110, "tokens_end": 440, "tokens_reread": 700, "refused": 2, "taken_back": 2})
        self.assertNotIn("XYZZY", json.dumps(found))

    def test_a_stretch_is_right_with_the_summary_on_either_side_of_the_hook(self):
        for session, early in (("s1", True), ("s2", False)):
            with self.subTest(early=early):
                self.start(session=session)
                before = len(self.logged())
                self.write(reply(1, "m1", 11), *[BOUNDARY, line("user", 2, "summary")] * early, session=session)
                self.start("compact", session)
                self.write(*[BOUNDARY, line("user", 2, "summary")] * (not early), reply(3, "m2", 22), *[BOUNDARY] * early, session=session)
                self.start("compact", session)
                self.assertEqual([one["tokens_start"] for one in self.logged()[before:]], [11, 22])

    def test_ending_a_stretch_twice_logs_one_event(self):
        made = random.Random(1728)
        self.start()
        for at in range(40):
            self.write(*(reply(at, f"m{at}-{n}", made.randrange(100)) for n in range(made.randrange(3))))
            before = len(self.logged())
            self.start("compact")
            first = len(self.logged())
            self.start("compact")
            self.assertLessEqual(first - before, 1)
            self.assertEqual(len(self.logged()), first)

    def test_a_stretch_that_is_lost_logs_nothing_and_gives_up_its_turn(self):
        chat = self.home / "s1.jsonl"
        for text in (None, "", "{", json.dumps(line("user", 1, "hi"))):
            with self.subTest(text=text):
                chat.unlink(missing_ok=True)
                if text is not None:
                    chat.write_text(text, encoding="utf-8")
                self.start()
                self.start("compact")
                self.assertEqual((self.logged(), self.version()), ([], "today"))
        self.write(reply(1, "m1", 1))
        with mock.patch.object(Store, "note", side_effect=KeyboardInterrupt), self.assertRaises(KeyboardInterrupt):
            self.start("compact")  # killed halfway
        self.start("compact")
        self.assertEqual((self.logged(), self.version()), ([], "today"))
        chat.unlink()
        chat.mkdir()
        self.assertIn("can't be read", self.start("compact") + self.start("compact"))

    def test_a_second_chat_ends_the_first_which_then_counts_no_more(self):
        self.start()
        self.write(reply(1, "m1", 1))
        self.start(session="s2")
        self.start("compact")
        self.assertEqual((len(self.logged()), self.version(), self.version("s2")), (1, "today", "lighter"))

    def test_turning_it_on_waits_and_turning_it_off_is_at_once(self):
        self.turn(False)
        self.start()
        self.turn(True)
        self.assertEqual(self.guard("workshop hold r/5")[0], 2)
        self.lighter()
        self.write(reply(1, "m1", 1))
        self.turn(False)
        self.assertEqual(self.guard("workshop note r/5 x")[0], 2)
        self.turn(True)
        before = len(self.logged())
        self.start("compact")
        self.assertEqual(len(self.logged()), before)

    def test_a_fault_of_the_trial_leaves_the_label_check_and_the_guard(self):
        made = random.Random(1728)
        for at, text in enumerate(("{", "[]", '{"s1": 2}', '{"s1": {}}', *("".join(made.choices('{}[]":,1as ', k=12)) for _ in range(20)))):
            with self.subTest(text):
                (self.root / "first-use-trial.json").write_text(text, encoding="utf-8")
                (self.home / "env").unlink(missing_ok=True)
                self.start("compact")
                self.assertIn("gh-check", (self.home / "env").read_text(encoding="utf-8"))
                self.assertEqual(self.guard(REFUSED[0])[0], 2)
                code, err, out = self.guard("workshop hold r/5", agent_id=f"a{at}")
                self.assertEqual((code, first_use.OPENING in err, out), (2, True, ""))

    def test_a_second_factor_has_each_pair_once_in_any_four(self):
        made = random.Random(1728)
        with mock.patch.object(first_use_trial, "FACTORS", [("today", "lighter"), ("a", "b")]):
            pairs = {f"{one}+{two}" for one, two in itertools.product(*first_use_trial.FACTORS)}
            for _ in range(200):
                turns = [made.choice(["", "today", "lighter", *sorted(pairs)])]
                for _ in range(made.randrange(4, 12)):
                    turns.append(first_use_trial.after(turns[-1]))
                for at in range(1, len(turns) - 3):
                    self.assertEqual(set(turns[at : at + 4]), pairs, turns)
            (self.home / "config.toml").write_text('[principal]\nfirst_use_trial = true\nshort_start_trial = true\n[repos.r]\npath = "/r"\n', encoding="utf-8")
            (self.root / "principal").mkdir()
            (self.root / "principal" / "CLAUDE.md").write_text("brief", encoding="utf-8")
            with mock.patch.object(first_use_trial.time, "sleep"):
                self.lighter()  # it goes on from an event with no second factor
            self.assertEqual(self.version(), "lighter+a")
            self.assertIn("additionalContext", self.guard("workshop hold r/5")[2])

    def test_the_guard_answers_alike_through_both_starts_and_loads_no_more(self):
        self.lighter()
        found = []
        for at, argv in enumerate(([str(PLUGIN / "bin" / "workshop")], [sys.executable, "-B", "-m", "workshop"])):
            event = json.dumps({"session_id": "s1", "agent_id": f"a{at}", "tool_input": {"command": "workshop hold r/5"}})
            done = subprocess.run([*argv, "acting-guard", "lead"], input=event, capture_output=True, text=True, cwd=PLUGIN)
            found.append((done.returncode, done.stdout, done.stderr))
        self.assertEqual(found[0], found[1])
        self.assertIn("additionalContext", found[0][1])
        code = "import sys; from workshop.acting_guard import main; main(['lead']); print([name for name in sys.modules if name.startswith('workshop.features')])"
        done = subprocess.run([sys.executable, "-B", "-c", code], input=json.dumps({"tool_input": {"command": "ls"}}), capture_output=True, text=True, cwd=PLUGIN)
        self.assertEqual(done.stdout, "[]\n", done.stderr)


class Figures(unittest.TestCase):
    def test_stats_has_the_median_of_each_version_side_by_side(self):
        log = [
            {"type": "principal_stretch", "repo": "workshop", "key": "lead", "version": version, **dict.fromkeys(first_use_trial.FIGURES, 0), "calls": calls, "tokens_start": start, "tokens_end": end}
            for version, calls, start, end in (("today", 10, 0, 20_000), ("today", 30, 0, 10_000), ("today", 99, 5, 5), ("lighter", 4, 0, 40_000))
        ]
        found = stats.stats_data(log, {})["first_use_trial"]
        self.assertEqual({version: (one["stretches"], one["calls"], one["calls_per_10k"]) for version, one in found.items()}, {"today": (3, 30, 17.5), "lighter": (1, 4, 1.0)})
        self.assertRegex(stats.stats(log, {}), r"today +lighter\n +stretches +3 +1\n(.*\n)+ +calls per 10,000 tokens grown +17\.5 +1\b")
        self.assertNotIn("first_use_trial", stats.stats_data([], {}))
        self.assertNotIn("First-use trial", stats.stats([], {}))


if __name__ == "__main__":
    unittest.main()
