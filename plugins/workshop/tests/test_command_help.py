"""`--help` or `-h` as the first word after a command prints its usage and does nothing else."""

import isolation  # noqa: F401
import contextlib
import io
import json
import os
import random
import re
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from workshop import __main__ as cli  # noqa: E402
from workshop import features, tools  # noqa: E402
from workshop.pipeline import ACTING  # noqa: E402
import test_otel  # noqa: E402

BIN = Path(__file__).resolve().parents[1] / "bin" / "workshop"
SHORTCUTS = re.findall(r"!= ([\w-]+) \]", BIN.read_text(encoding="utf-8"))  # started by bin/workshop itself
NAMES = list(dict.fromkeys([*cli.COMMANDS, *features.gather("COMMANDS", cli.COMMANDS, "__main__.py"), *SHORTCUTS]))
ACTS = [name for name in NAMES if name in {*ACTING, *tools._unmarked(), "reset-auto", "follow-up"}]
PAGES = [BIN.parents[3] / "docs" / "reference" / "commands.md", BIN.parents[3] / "claude" / "skills" / "use-workshop" / "SKILL.md"]


def snapshot(folder):
    return {str(path.relative_to(folder)): path.read_bytes() for path in folder.rglob("*") if path.is_file()}


class Help(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.home = Path(folder.name)
        patch = mock.patch.dict(os.environ, {"HOME": folder.name, "XDG_CONFIG_HOME": f"{folder.name}/.config", "XDG_STATE_HOME": f"{folder.name}/state"})
        patch.start()
        self.addCleanup(patch.stop)

    def configure(self):
        config = self.home / ".config" / "workshop" / "config.toml"
        config.parent.mkdir(parents=True)
        config.write_text(f'[repos.r]\npath = "{self.home}"\n', encoding="utf-8")
        state = self.home / "state" / "workshop"
        state.mkdir(parents=True)
        (state / "events.jsonl").write_text(json.dumps({"at": 1, "type": "resumed", "repo": "r", "key": "7"}) + "\n", encoding="utf-8")

    def ask_each(self):
        self.assertIn("suite", SHORTCUTS)
        self.assertIn("hide-tokens", SHORTCUTS)
        for name in NAMES:
            for flag in ("--help", "-h"):
                with self.subTest(name=name, flag=flag), contextlib.redirect_stdout(io.StringIO()) as out, mock.patch.object(subprocess, "Popen") as outside:
                    code = cli.dispatch([name, flag])
                    said = out.getvalue()
                    self.assertEqual(code, 0)
                    outside.assert_not_called()
                    self.assertTrue(said.startswith("Usage: workshop "), said)
                    self.assertEqual({form.split()[0] for form in cli.forms(said.strip())}, {name})

    def test_each_command_prints_its_usage_and_changes_nothing(self):
        self.configure()
        before = snapshot(self.home)
        self.ask_each()
        self.assertEqual(snapshot(self.home), before)

    def test_help_needs_no_config(self):
        self.ask_each()
        self.assertEqual(snapshot(self.home), {})

    def test_every_form_of_the_command_is_printed(self):
        with contextlib.redirect_stdout(io.StringIO()) as out:
            cli.dispatch(["follow-ups", "--help"])
        self.assertEqual(out.getvalue().splitlines()[0], "Usage: workshop follow-ups [--json] | follow-ups file|skip <number>...")

    def said(self, name):
        with contextlib.redirect_stdout(io.StringIO()) as out:
            self.assertEqual(cli.dispatch([name, "--help"]), 0)
        return out.getvalue()

    def test_each_acting_command_says_what_it_does_what_comes_next_and_the_undo(self):
        for name in ACTS:
            with self.subTest(name):
                usage, *does = self.said(name).splitlines()
                self.assertTrue(usage.startswith(f"Usage: workshop {name}"))
                self.assertEqual([line.partition(": ")[0] for line in does], ["What it does", "Next", "Undo"])
                self.assertTrue(all(line.partition(": ")[2] for line in does))
                self.assertLessEqual(len(" ".join(does).split()), 130)  # short enough to read in one go
                self.assertEqual(self.said(name), "\n".join([usage, *does, ""]))

    def test_help_is_the_same_each_time_whatever_follows_it(self):
        self.configure()
        before, pick = snapshot(self.home), random.Random(1469)
        for _ in range(300):
            name = pick.choice(NAMES)
            words = [name, pick.choice(("--help", "-h")), *pick.choices(("r/7", "--stop", "--json", "go", "drop", "", "a note | b"), k=pick.randrange(4))]
            with self.subTest(words), contextlib.redirect_stdout(io.StringIO()) as out:
                self.assertEqual((cli.dispatch(words), out.getvalue()), (0, self.said(name)))
        self.assertEqual(snapshot(self.home), before)

    def test_no_words_that_act_come_without_a_text(self):
        pick, acting = random.Random(1469), 0
        for _ in range(3000):
            words = [pick.choice(NAMES), *pick.choices(("r/7", "7", "--stop", "--json", "go", "no", "drop", "add", "apply", "file", "on", "off", "--top", "10m", "yes"), k=pick.randrange(4))]
            if tools.refuses_words(words):
                acting += 1
                self.assertIn("\nUndo: ", cli.help_text(words[0]), words)
        self.assertGreater(acting, 500)

    def test_a_command_that_only_reads_prints_its_usage_alone(self):
        for name in ("status", "explain", "needs-you", "list", "stats"):
            self.assertEqual(len(self.said(name).splitlines()), 1, name)

    def test_note_and_send_to_say_which_steps_run_again(self):
        note, sent = self.said("note"), self.said("send-to")
        for wanted in ("unread note goes back to `build` before it ships", "`--stop` also ends the step at work and stops the run"):
            self.assertIn(wanted, note)
        for wanted in ("that step and every step after it run again", "Their reports are renamed `stale-<n>.<name>`", "unread note goes back to `build`"):
            self.assertIn(wanted, sent)

    def test_a_text_names_each_act_that_reaches_outside_the_machine(self):
        for name, *acts in (
            ("start", "work item gets a comment"), ("retry", "comment on the work item"), ("rethink", "comment on the work item"), ("override", "comment on the work item"), ("drop", "comment on the work item"), ("send-to", "comment on the work item"),
            ("answer", "comment on the work item"), ("approve", "At some gates it also pushes, posts, changes work items or edits standing decisions", "sends the report to the places it names", "pushes the fix to the PR", "posts the report on the work item", "make, close or comment on work items", "push fixes and post replies"), ("note", "gets a comment and is marked blocked", "with a comment on the work item"), ("published", "posts its whole report", "marks the work item done"),
            ("merge", "every open PR below it merges too", "pushes to the PR"), ("merge-listed", "every open PR below them", "approves none"), ("merge-soon", "mark a draft ready", "push an update", "fix of a conflict", "back to draft"), ("merge-wait", "mark a draft ready", "push an update", "fix of a conflict", "back to draft"),
            ("hold", "still lands", "force-push"), ("decide", "makes a new work item", "fit no option can be sent"), ("queue", "goes to the person", "no label"),
        ):
            for act in acts:
                with self.subTest(name, act=act):
                    self.assertIn(act, self.said(name))

    def test_the_old_name_of_a_command_is_left_out_of_the_list_and_keeps_its_help(self):
        with contextlib.redirect_stdout(io.StringIO()) as out:
            cli.dispatch(["help"])
        self.assertIn("\n  merge-soon\n", out.getvalue())
        self.assertNotIn("land-soon", out.getvalue())
        self.assertEqual(self.said("land-soon"), self.said("merge-soon").replace("merge-soon", "land-soon"))

    def test_a_text_claims_no_more_than_the_code_holds_to(self):
        for name, claim in (
            ("ask", "A finished run isn't held"), ("merge-listed", "can first merge the base into that commit"), ("merge-cancel", "starts no merge of that PR"), ("start", "stop a new run that builds"),
            ("talk", "or the tick still can"), ("decisions", "Later runs that read the file"), ("lead", "or opens one where there is none"), ("page", "takes off lines whose work item has ended"), ("override", "Most often the step after it"),
        ):
            with self.subTest(name):
                self.assertIn(claim, self.said(name))

    def test_a_text_says_what_its_own_command_does_and_no_other(self):
        for name in ACTS:
            with self.subTest(name):
                does = self.said(name).split("\n", 1)[1].partition("\nUndo: ")[0]
                self.assertEqual([other for other in re.findall(r"`workshop ([\w-]+)", does) if other in ACTS and other != name], [])
        for name, other in (("override", "send-to"), ("approve", "send-to"), ("drop", "start"), ("answer", "note")):
            with self.subTest(name, undo=other):
                self.assertEqual(re.findall(rf"`workshop {other}[^`]*`", self.said(name)), [f"`workshop {other} --help`"])

    def test_an_undo_that_stops_a_run_works_once_the_plan_has_done_lines(self):
        for name in ACTS:
            with self.subTest(name):
                self.assertEqual([call for call in re.findall(r"`workshop note [^`]*--stop[^`]*`", self.said(name)) if "--no-done-line" not in call], [])

    def test_the_docs_and_the_skill_point_to_the_text_and_hold_no_copy(self):
        lines = [line for name in ACTS for line in self.said(name).splitlines()[1:]]
        for page in PAGES:
            text = page.read_text(encoding="utf-8")
            self.assertIn("`workshop <command> --help`", text, page)
            self.assertEqual([line for line in lines if line.partition(": ")[2] in text and len(line) > 40], [], page)

    def test_a_command_that_does_not_exist_still_exits_2(self):
        with contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(cli.dispatch(["nothing", "--help"]), 2)

    def test_a_later_help_stays_in_the_note(self):
        self.configure()
        with mock.patch.object(cli.Engine, "retry") as retry, mock.patch.object(cli.Engine, "explain", return_value=""), mock.patch.object(cli.Store, "find"), contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(cli.dispatch(["retry", "7", "see --help"]), 0)
        self.assertIn("see --help", retry.call_args.args)

    def test_the_launcher_prints_usage_for_the_commands_it_starts_itself(self):
        for name in SHORTCUTS:
            for flag in ("--help", "-h"):
                with self.subTest(name=name, flag=flag):
                    done = subprocess.run([str(BIN), name, flag], input="", capture_output=True, text=True)
                    self.assertEqual((done.returncode, done.stdout.split()[:3]), (0, ["Usage:", "workshop", name]), done.stderr)

    def test_help_after_the_suite_separator_reaches_the_program(self):
        program = self.home / "stand-in"
        program.write_text('#!/bin/sh\necho "$@"\n', encoding="utf-8")
        program.chmod(0o755)
        for argv in (["suite", "--", "sh", str(program), "--help"], ["suite", "sh", str(program), "-h"]):
            with self.subTest(argv):
                done = subprocess.run([str(BIN), *argv], capture_output=True, text=True)
                self.assertEqual(done.stdout, f"{argv[-1]}\n", done.stderr)

    def test_a_run_agent_is_still_refused_help_on_an_acting_command(self):
        self.assertTrue(tools.refuses_words(["approve", "--help"]))


class SendPast(test_otel.Telemetry):
    def test_send_past_help_sends_nothing(self):
        config = self.folder / "config.toml"
        config.write_text("[repos]\n", encoding="utf-8")
        self.note("resumed")
        self.set_up()
        with mock.patch.dict(os.environ, {"WORKSHOP_CONFIG": str(config)}), contextlib.redirect_stdout(io.StringIO()):
            cli.dispatch(["send-past", "--help"])
        self.assertEqual(self.sent(), [])


if __name__ == "__main__":
    unittest.main()
