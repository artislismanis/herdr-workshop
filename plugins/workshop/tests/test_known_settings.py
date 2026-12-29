"""The warning for a setting workshop doesn't know, and the refusal of a wrong limit: features/known_settings.py."""

import isolation  # noqa: F401
import contextlib
import io
import json
import math
import os
import random
import tempfile
import tomllib
import unittest
from pathlib import Path
from unittest import mock

import test_config_examples as examples

from workshop.__main__ import main
from workshop.features import known_settings, principal_wait
from workshop.shell import ToolError

MARK = "zzmarkerword"
WHOLE, AMOUNTS = ("max_active", "max_waiting"), ("done_hours", "operator.stops_usd", "operator.daily_usd")
TAKES = {**dict.fromkeys(WHOLE, "must be a whole number, 0 or more"), **dict.fromkeys(AMOUNTS, "must be a number, 0 or more")}
TABLES = ((), ("repos", "app"), ("operator",))
BASE = '[repos.app]\npath = "~/src/app"\nsource = "markdown"\nintents = "~/intents/app"\n'
LETTERS = "abc_-. MAX\n\t\"'\\éжع中\u2028"


def toml(value):
    if isinstance(value, dict):
        return "{" + ", ".join(f"{toml(key)} = {toml(one)}" for key, one in value.items()) + "}"
    if isinstance(value, list):
        return "[" + ", ".join(map(toml, value)) + "]"
    if isinstance(value, float) and not math.isfinite(value):
        return str(value)
    return json.dumps(value, ensure_ascii=False)


def config(settings, base=BASE):
    """The base config with each setting added, its name a path from the top."""
    table = tomllib.loads(base)
    for path, value in settings.items():
        at = table
        for key in path[:-1]:
            at = at.setdefault(key, {})
        at[path[-1]] = value
    return "".join(f"{toml(key)} = {toml(value)}\n" for key, value in table.items())


def setting(name, value):
    return {tuple(name.split(".")): value}


def strange(rng):
    """A key workshop can't know, as each starts with `zz`."""
    return "zz" + "".join(rng.choice(LETTERS) for _ in range(rng.randint(0, 8)))


def marked(rng):
    return rng.choice([MARK, [MARK], {MARK: MARK}, f"{MARK}\n{MARK}"])


def strangers(rng):
    return {(*table, strange(rng)): marked(rng) for table in TABLES for _ in range(rng.randint(1, 3))}


class Command(unittest.TestCase):
    """Runs the command on a config, in a home of its own."""

    def command(self, text, *argv):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        file = Path(folder.name) / "config.toml"
        file.write_text(text, encoding="utf-8")
        out = io.StringIO()
        env = {"HOME": folder.name, "WORKSHOP_CONFIG": str(file), "XDG_STATE_HOME": folder.name}
        with mock.patch.dict(os.environ, env), contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            code = main(list(argv))
        return code, out.getvalue().replace(folder.name, "<home>")

    doctor = examples.Loads.doctor


class Unknown(unittest.TestCase):
    def test_each_table_is_named(self):
        cfg = {"zz_top": 1, "repos": {"my-app": {"zz_repo": 1}}, "operator": {"zz_operator": 1}}
        self.assertEqual(
            known_settings.unknown(cfg),
            ["workshop doesn't know `zz_top` at the top level", "workshop doesn't know `zz_repo` in [repos.my-app]", "workshop doesn't know `zz_operator` in [operator]"],
        )

    def test_a_close_key_of_the_same_table_is_named(self):
        for key, meant in (("max_activ", "max_active"), ("max-active", "max_active"), ("MAX_ACTIVE", "max_active"), ("opertor", "operator"), ("repo", "repos")):
            with self.subTest(key):
                self.assertEqual(known_settings.unknown({key: 1}), [f"workshop doesn't know `{key}` at the top level. Did you mean `{meant}`?"])
        self.assertEqual(known_settings.unknown({"operator": {"daly_usd": 1}}), ["workshop doesn't know `daly_usd` in [operator]. Did you mean `daily_usd`?"])

    def test_a_source_setting_straight_under_a_repo_is_warned_of(self):
        for key in ("provider", "prefix", "command", "trusted"):
            with self.subTest(key):
                (line,) = known_settings.unknown({"repos": {"app": {key: 1}}})
                self.assertIn(f"`{key}` in [repos.app]", line)

    def test_a_name_with_a_line_break_stays_on_one_line(self):
        lines = known_settings.unknown({"zz\nкей": 1, "repos": {"a\u2028b": {"zz": 1}}})
        self.assertEqual(lines, ["workshop doesn't know `'zz\\nкей'` at the top level", "workshop doesn't know `zz` in [repos.'a\\u2028b']"])

    def test_the_example_config_has_no_warning_or_refusal_with_its_comments_on_or_off(self):
        turned_on = {}
        for at, table, _ in examples.example_lines(examples.REFERENCE):
            inner = turned_on
            for key in at:
                inner = inner.setdefault("app" if key == "*" else key, {})
                inner = inner[-1] if isinstance(inner, list) else inner
            for key, value in table.items():
                if isinstance(value, dict):
                    inner.setdefault(key, {})
                else:
                    inner[key] = value
        self.assertIn("medium_pipeline", turned_on["repos"]["app"])
        self.assertIn("stops_usd", turned_on["operator"])
        for cfg in (tomllib.loads(examples.REFERENCE), turned_on):
            self.assertEqual((known_settings.unknown(cfg), known_settings.check_config(cfg)), ([], ""))


class Limits(Command):
    def test_a_wrong_value_is_refused_by_name_and_never_printed(self):
        wrong = {**dict.fromkeys(WHOLE, (-1, 1.5, True, "3")), **dict.fromkeys(AMOUNTS, (-1, True, "5", math.nan))}
        for name, values in wrong.items():
            for value in values:
                with self.subTest(name, value=value):
                    self.assertEqual(known_settings.check_config(tomllib.loads(config(setting(name, value)))), f"{name} {TAKES[name]}")

    def test_a_right_value_passes(self):
        right = {**dict.fromkeys(WHOLE, (0, 3)), **dict.fromkeys(AMOUNTS, (0, 5, 1.5, math.inf))}
        for name, values in right.items():
            for value in values:
                with self.subTest(name, value=value):
                    self.assertEqual(known_settings.check_config(tomllib.loads(config(setting(name, value)))), "")

    def test_tick_status_and_doctor_all_stop_on_it(self):
        for name in TAKES:
            text = config(setting(name, MARK))
            for argv in (["tick"], ["status"], ["doctor", "--no-launch"]):
                with self.subTest(name, command=argv[0]):
                    code, said = self.command(text, *argv)
                    self.assertEqual(code, 1, said)
                    self.assertIn(f"config.toml: {name} {TAKES[name]}", said)
                    self.assertNotIn(MARK, said)

    def test_a_config_with_none_of_them_runs(self):
        self.assertEqual(self.command(config({}), "status")[0], 0)

    def test_an_older_message_still_comes_first(self):
        said = self.command(config({("max_usd",): -1, ("max_active",): -1}), "status")[1]
        self.assertIn("max_usd in", said)
        self.assertNotIn("max_active", said)

    def test_the_next_look_of_a_wait_names_it(self):
        for name in TAKES:
            with self.subTest(name), tempfile.TemporaryDirectory() as folder:
                file = Path(folder) / "config.toml"
                file.write_text(config(setting(name, MARK)), encoding="utf-8")
                with mock.patch.dict(os.environ, {"WORKSHOP_CONFIG": str(file)}), self.assertRaises(ToolError) as stop:
                    next(principal_wait.looked(mock.Mock(), {}, "", {}, {}))
                self.assertEqual(str(stop.exception), f"{file}: {name} {TAKES[name]}")


class Warnings(Command):
    def test_doctor_warns_and_still_passes(self):
        code, said = self.doctor(config({("max_activ",): MARK, ("repos", "app", "zz_repo"): MARK, ("operator", "zz_operator"): MARK}))
        self.assertEqual(code, 0, said)
        for line in ("warning: workshop doesn't know `max_activ` at the top level. Did you mean `max_active`?", "`zz_repo` in [repos.app]", "`zz_operator` in [operator]"):
            self.assertIn(line, said)
        self.assertNotIn(MARK, said)

    def test_doctor_names_a_mistyped_repos_table_before_it_stops(self):
        code, said = self.doctor(BASE.replace("[repos.app]", "[repo.app]"))
        self.assertEqual(code, 1, said)
        self.assertLess(said.index("`repo` at the top level. Did you mean `repos`?"), said.index("workshop: repos"))

    def test_an_unknown_key_never_changes_how_a_command_ends(self):
        rng = random.Random(1666)
        for base in (BASE, BASE + "stak = true\n", BASE.replace('"markdown"', '"nowhere"')):
            plain = self.command(config({}, base), "status")
            code = self.doctor(config({}, base))[0]
            for _ in range(5):
                added = strangers(rng)
                with self.subTest(base=base, added=added):
                    text = config(added, base)
                    self.assertEqual(self.command(text, "status"), plain)
                    self.assertEqual(self.doctor(text)[0], code)

    def test_no_message_prints_a_value(self):
        rng = random.Random(16660)
        for _ in range(300):
            added = strangers(rng) | setting(rng.choice(list(TAKES)), marked(rng))
            with self.subTest(added=added):
                cfg = tomllib.loads(config(added))
                lines = known_settings.unknown(cfg)
                self.assertEqual(len(lines), len(added) - 1)
                said = [*lines, known_settings.check_config(cfg)]
                self.assertTrue(all(one.isprintable() for one in said), said)
                self.assertNotIn(MARK, " ".join(said))


if __name__ == "__main__":
    unittest.main()
