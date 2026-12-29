"""The grouped list `workshop help` prints, and the short answers to a wrong name or a missing word."""

import isolation  # noqa: F401
import os
import random
import re
import tempfile
import unittest
from collections import Counter
from pathlib import Path
from unittest import mock

from test_features import ECHO, added, listed_forms, run
from workshop import __main__ as cli, command_list, features

FIVE = ["Every day", "Steer a run", "Plan work", "Pull requests", "This machine"]
HOOKS = {"session-token", "label-check", "acting-guard", "hide-tokens", "question-guard", "typed-go"}
LAST = "For more on one command: workshop <command> --help"
BIN = Path(__file__).resolve().parents[1] / "bin" / "workshop"


def gathered():
    return features.gather("COMMANDS", cli.COMMANDS, "__main__.py")


def every_form():
    return cli.forms(cli.full_usage(gathered()))


def every_command():
    """From each place that can have one, the launcher included."""
    shortcuts = re.findall(r"!= ([\w-]+) \]", BIN.read_text(encoding="utf-8"))
    return {*cli.COMMANDS, *gathered(), *shortcuts, *(form.split()[0] for form in every_form())}


def headings(said):
    return [line for line in said.splitlines()[1:-1] if line and not line.startswith(" ")]


def faults(under, hooks, commands):
    """What breaks the rule that each command is under one heading or in the hook set."""
    placed = Counter([*(name for names in under.values() for name in names), *hooks])
    return sorted(
        [f"{name} has no place in command_list.py" for name in commands - set(placed)]
        + [f"{name} has two places" for name, count in placed.items() if count > 1]
        + [f"{name} is no command" for name in set(placed) - commands]
    )


class Configured(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        config = Path(folder.name) / "config.toml"
        config.write_text("[repos]\n", encoding="utf-8")
        patch = mock.patch.dict(os.environ, {"WORKSHOP_CONFIG": str(config), "XDG_STATE_HOME": folder.name})
        patch.start()
        self.addCleanup(patch.stop)


class TheList(Configured):
    def said(self):
        code, out, err = run("help")
        self.assertEqual((code, err), (0, ""))
        return out

    def test_it_has_each_form_on_a_line_of_its_own_under_the_five_headings(self):
        said = self.said()
        lines = said.splitlines()
        self.assertTrue(lines[0].startswith("Usage: workshop <command>"), lines[0])
        self.assertEqual(lines[-1], LAST)
        self.assertEqual(headings(said), FIVE)
        self.assertEqual(Counter(listed_forms(said)), Counter(form for form in every_form() if form.split()[0] not in HOOKS | command_list.OLD_NAMES))
        self.assertEqual([line for line in lines[1:-1] if line and line not in FIVE and not re.match(r"  \S", line)], [])

    def test_the_hook_commands_are_left_out_and_keep_their_help(self):
        self.assertEqual(command_list.HOOKS, HOOKS)
        self.assertEqual(HOOKS & {form.split()[0] for form in listed_forms(self.said())}, set())
        for name in HOOKS:
            with self.subTest(name):
                code, out, _ = run(name, "--help")
                self.assertEqual((code, out.split()[:3]), (0, ["Usage:", "workshop", name]))

    def test_the_other_ways_to_ask_print_the_same(self):
        for flag in ("--help", "-h"):
            with self.subTest(flag):
                self.assertEqual(run(flag), (0, self.said(), ""))

    def test_it_needs_no_config_and_names_a_file_that_wont_import(self):
        with mock.patch.dict(os.environ, {"WORKSHOP_CONFIG": "/nowhere/config.toml"}):
            self.assertEqual(run("--help")[0], 0)
            with added(bad="import no_such_module\n"):
                code, out, err = run("help")
        self.assertEqual((code, out), (1, ""))
        self.assertIn("features/bad.py won't import", err)

    def test_a_command_with_no_heading_goes_under_more(self):
        with added(echo=ECHO):
            said = self.said()
        self.assertEqual(headings(said), [*FIVE, "More"])
        self.assertIn("\nMore\n  echo <word>\n", said)

    def test_no_command_prints_the_list_to_stderr(self):
        for argv in ((), ("",), ("", "--help")):
            with self.subTest(argv):
                self.assertEqual(run(*argv), (2, "", self.said()))


class OnePlace(unittest.TestCase):
    def test_each_command_has_one_heading_or_is_a_hook(self):
        self.assertEqual(faults(command_list.HEADINGS, command_list.HOOKS | command_list.OLD_NAMES, every_command()), [])

    def test_the_check_finds_each_way_to_break_the_rule(self):
        under = {"One": ("a", "b"), "Two": ("b", "h", "gone")}
        self.assertEqual(faults(under, {"h"}, {"a", "b", "h", "lost"}), ["b has two places", "gone is no command", "h has two places", "lost has no place in command_list.py"])

    def test_the_list_keeps_the_rule_whatever_commands_there_are(self):
        pick, real = random.Random(1668), every_form()
        for _ in range(300):
            made_up = [f"new-{number} <word>" for number in range(pick.randrange(4))]
            forms = [*pick.sample(real, pick.randrange(len(real) + 1)), *made_up]
            pick.shuffle(forms)
            said = command_list.listed(forms)
            with self.subTest(forms):
                self.assertEqual(Counter(listed_forms(said)), Counter(form for form in forms if form.split()[0] not in HOOKS | command_list.OLD_NAMES))
                self.assertEqual(headings(said), [name for name in [*FIVE, "More"] if name in headings(said)])
                self.assertEqual(sorted(listed_forms(said.partition("\nMore\n")[2])), sorted(made_up))


class UnknownName(Configured):
    def one_line(self, *argv):
        code, out, err = run(*argv)
        self.assertEqual((code, out, len(err.splitlines())), (2, "", 1), err)
        return err

    def meant(self, said):
        return re.findall(r"Did you mean `workshop ([\w-]+)`", said)

    def test_it_names_the_closest_command_where_one_is_near(self):
        for typed, near in (("retyr", ["retry"]), ("aprove", ["approve"]), ("needsyou", ["needs-you"]), ("Status", ["status"]), ("MERGE", ["merge"]), ("xyz", [])):
            with self.subTest(typed):
                said = self.one_line(typed)
                self.assertIn(f"'{typed}'", said)
                self.assertEqual(self.meant(said), near)

    def test_help_on_it_gets_the_same_line(self):
        for flag in ("--help", "-h"):
            with self.subTest(flag):
                self.assertEqual(self.one_line("retyr", flag), self.one_line("retyr"))

    def test_it_needs_no_config(self):
        with mock.patch.dict(os.environ, {"WORKSHOP_CONFIG": "/nowhere/config.toml"}):
            self.assertEqual(self.meant(self.one_line("retyr")), ["retry"])

    def test_a_control_character_is_escaped(self):
        for typed, shown in (("a\nb", r"a\nb"), ("a\rb", r"a\rb"), ("a\x1b[2Jb", r"a\x1b[2Jb"), ("a\u2028b", r"a\u2028b")):
            with self.subTest(shown):
                self.assertIn(shown, self.one_line(typed))

    def test_a_slip_on_a_hook_command_never_names_one(self):
        pick, forms = random.Random(1668), every_form()
        for hook in sorted(HOOKS):
            for _ in range(100):
                at = pick.randrange(len(hook))
                slip = pick.choice((hook[:at] + hook[at + 1 :], hook[:at] + pick.choice("aeiost-") + hook[at:], hook[:at] + hook[at] + hook[at:], hook.upper(), hook))
                with self.subTest(slip):
                    self.assertEqual(set(self.meant(command_list.unknown(slip, forms))) & HOOKS, set())


class WrongWords(Configured):
    def own_help(self, name, *argv):
        self.assertEqual(run(*argv), (2, "", cli.help_text(name)))

    def test_a_missing_word_prints_the_help_of_that_command(self):
        needs = cli.COMMANDS | {name: one.needs for name, one in gathered().items()}
        for name, count in needs.items():
            if count:
                with self.subTest(name):
                    self.own_help(name, name)

    def test_the_json_flag_is_not_the_missing_word(self):
        self.own_help("explain", "explain", "--json")

    def test_lead_and_workstream_print_their_own_help_on_a_wrong_word(self):
        for argv in (("lead", "soon"), ("lead", "--now"), ("workstream", "up", "r/1"), ("workstream", "on", "r/1", "5", "more")):
            with self.subTest(argv):
                self.own_help(argv[0], *argv)

    def test_a_command_the_launcher_starts_is_not_called_unknown(self):
        for name in ("suite", "hide-tokens"):
            with self.subTest(name):
                self.own_help(name, name)


if __name__ == "__main__":
    unittest.main()
