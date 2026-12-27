"""`[operator]` and `[principal]` in config.toml, and the old `[lead]` that held the keys of both: docs/how-to/change-a-pipeline.md, Old words."""

import isolation  # noqa: F401
import copy
import json
import random
import re
import unittest
from pathlib import Path
from unittest import mock

import test_cli
import test_workstream_lead
from workshop import doctor, followups, launch, pipeline, tick, without_me, workstream_lead
from workshop.features import plan_clash, question_guard
from workshop.saved_names import OLD_TABLE

SET = {
    "operator": {"enabled": True, "model": "m", "daily_usd": 1.5, "stops_usd": 2.5, "act": ["work_items", "merge"]},
    "principal": {"name": "Boss", "mcp": ["slack"], "allow": ["gh pr merge"], "block_questions": False, "remote_control": True},
}
OLD = {"lead": SET["operator"] | SET["principal"]}
REPO = Path(__file__).parents[3]


def old_check(cfg):
    """A copy of the check at startup from when `[lead]` was the only table."""
    lead = cfg.get("lead", {})
    if not isinstance(lead, dict):
        return "lead must be a table"
    name = lead.get("name", "Principal")
    if not (isinstance(name, str) and name.strip()):
        return "lead.name must be text, and not blank"
    act = lead.get("act", [])
    if not isinstance(act, list) or not all(isinstance(word, str) for word in act) or {pipeline.new_word("act", word) for word in act} - set(launch.ACTS):
        return f"lead.act must be a list of words from {', '.join(launch.ACTS)}"
    if not isinstance(lead.get("block_questions", True), bool):
        return "lead.block_questions must be true or false"
    if not isinstance(lead.get("remote_control", False), bool):
        return "lead.remote_control must be true or false"
    return ""


class Settings(unittest.TestCase):
    def test_the_two_tables_hold_each_key_once(self):
        self.assertEqual({table: set(keys) for table, keys in OLD_TABLE.items()}, {table: set(found) for table, found in SET.items()})

    def test_property_the_old_table_alone_gives_what_it_gave(self):
        made = random.Random(1314)
        values = {
            "act": (["fix"], ["tickets", "land"], ["nope"], [3], "fix"), "name": ("Boss", "", " ", 3), "block_questions": (True, False, "true", 1),
            "remote_control": (True, False, "true", None), "enabled": (True, False), "model": ("m",), "daily_usd": (0, 2.5), "stops_usd": (0, 9), "mcp": ([], ["slack"]), "allow": ([], ["restore"]),
        }
        good = 0
        for _ in range(2000):
            cfg = made.choice(({}, {"lead": "Principal"}, *[{"lead": {key: made.choice(values[key]) for key in made.sample(sorted(values), made.randint(0, 5))}}] * 20))
            was = copy.deepcopy(cfg)
            with self.subTest(cfg=cfg):
                self.assertEqual(launch.bad_roles(cfg), old_check(cfg))
                if not old_check(cfg):
                    good += 1
                    self.assertEqual(pipeline.role_settings(cfg, "operator") | pipeline.role_settings(cfg, "principal"), cfg.get("lead", {}))
                    self.assertEqual(launch.acts_of(cfg), frozenset(pipeline.new_word("act", word) for word in cfg.get("lead", {}).get("act", [])))
                self.assertEqual(cfg, was)
        self.assertGreater(good, 500)

    def test_the_new_table_wins_and_a_key_in_the_old_one_alone_counts(self):
        cfg = {"lead": {"daily_usd": 1, "stops_usd": 2, "name": "Old"}, "operator": {"daily_usd": 0}, "principal": {"name": "New"}}
        self.assertEqual(pipeline.role_settings(cfg, "operator"), {"daily_usd": 0, "stops_usd": 2})
        self.assertEqual(pipeline.role_settings(cfg, "principal"), {"name": "New"})

    def test_a_fault_names_the_table_that_holds_it(self):
        faults = {"operator": ({"act": ["nope"]},), "principal": ({"name": ""}, {"block_questions": 1}, {"remote_control": "on"})}
        for table, found in faults.items():
            self.assertEqual(launch.bad_roles({table: "x"}), f"{table} must be a table")
            for one in found:
                for cfg in ({table: one}, {table: one, "lead": {}}, {"lead": one, table: {}}):
                    with self.subTest(cfg=cfg):
                        holder = next(name for name, value in cfg.items() if value == one)
                        self.assertTrue(launch.bad_roles(cfg).startswith(f"{holder}.{next(iter(one))} must be "), launch.bad_roles(cfg))
        for old in ("tickets", "work_items"):
            for table in ("lead", "operator"):
                self.assertEqual((launch.bad_roles({table: {"act": [old]}}), launch.acts_of({table: {"act": [old]}})), ("", {"work_items"}))


class Readers(unittest.TestCase):
    """Each place that reads the settings gets the same from the old table as from the two new ones."""

    def both(self, read):
        for cfg in (SET, OLD, {"lead": OLD["lead"] | {key: None for key in ("model", "name", "mcp")}, **SET}):
            with self.subTest(tables=sorted(cfg)):
                yield read(cfg | {"repos": {}})

    def test_the_operator_gets_its_own(self):
        engine = mock.Mock()
        engine.store.all.return_value = [mock.Mock(repo="r")]
        with mock.patch.multiple(tick.operator, consult=mock.DEFAULT, consult_stopped=mock.DEFAULT, consult_proposals=mock.DEFAULT) as asked, \
                mock.patch.object(tick.features, "having", return_value={}), mock.patch.object(tick.reconcile, "consult", return_value=[]), mock.patch.object(tick.followups, "consult", return_value=[]):
            for one in asked.values():
                one.return_value = None
            for _ in self.both(lambda cfg: tick.consult_operator(engine, cfg)):
                self.assertEqual([one.call_args.args[-1] for one in asked.values()], [SET["operator"]] * 3)
        with mock.patch.object(plan_clash, "weigh", return_value=None) as weigh:
            for _ in self.both(lambda cfg: plan_clash.consult(engine, cfg)):
                self.assertEqual(weigh.call_args.args[-1], SET["operator"])

    def test_the_follow_ups_go_by_its_budget_and_its_model(self):
        for table in ("lead", "operator"):
            self.assertEqual(followups.consult(None, {table: {"enabled": False}}), [])  # with no engine, any read past this fails
        engine = mock.Mock()
        engine.store.files.return_value = Path("/nowhere")
        engine.tools.claude.return_value = {"result": ""}
        run = mock.Mock(repo="r", key="1")
        with mock.patch.object(followups, "open_work_items", return_value={}):
            for found in self.both(lambda cfg: followups.ask(engine, cfg, run, {})):
                self.assertEqual((found["failed"], engine.tools.claude.call_args.args[1]), ("", "m"))

    def test_the_guards_of_the_principal(self):
        self.assertEqual(list(self.both(lambda cfg: question_guard.before(mock.Mock(), cfg, {}))), [(0, "")] * 3)
        with mock.patch.object(without_me, "drives_itself", return_value="") as drives:
            for _ in self.both(lambda cfg: without_me.label_guard(json.dumps({"tool_input": {"command": "true"}}), cfg)):
                self.assertEqual(drives.call_args.args[-1], "Boss")


class Connectors(test_workstream_lead.Lead):
    def test_a_lead_opens_with_those_of_the_principal(self):
        self.on()
        given = []
        self.engine.tools.open_workstream_lead = lambda home, brief, servers, allow, label: given.append((servers, allow)) or ""
        for cfg in (SET, OLD):
            workstream_lead.open_session(self.engine, test_workstream_lead.CFG | cfg, "DE-1")
        self.assertEqual(given, [(["slack"], ["gh pr merge"])] * 2)


class CommandLine(unittest.TestCase):
    setUp, run_main = test_cli.Cli.setUp, test_cli.Cli.run_main

    def test_the_principal_opens_with_its_own(self):
        new = '[operator]\nact = ["work_items"]\n[principal]\n{0}[repos]\n'
        for text in (new, '[lead]\nact = ["tickets"]\n{0}[repos]\n'):
            with self.subTest(text=text), mock.patch.object(test_cli.cli.Tools, "open_principal") as opened:
                self.config.write_text(text.format('name = "Boss"\nmcp = ["slack"]\nallow = ["gh pr merge"]\nremote_control = true\n'), encoding="utf-8")
                self.assertEqual(self.run_main("lead"), (0, ""))
                self.assertEqual((opened.call_args.args[1:], opened.call_args.kwargs), ((["slack"], ["gh pr merge"], "Boss", "[ai]"), {"fresh": False, "remote_control": True}))

    def test_a_table_with_a_fault_stops_each_command(self):
        for text, said in (("operator = 1\n", "operator must be a table"), ("principal = []\n", "principal must be a table"), ('[operator]\nact = ["x"]\n', "operator.act must be"), ("[principal]\nname = 1\n", "principal.name must be")):
            for command in ("status", "lead", "tick"):
                with self.subTest(text=text, command=command):
                    self.config.write_text(text, encoding="utf-8")
                    code, err = self.run_main(command)
                    self.assertEqual((code, f"workshop: {self.config}: {said}" in err), (1, True), err)


class Doctor(unittest.TestCase):
    def test_it_lists_each_key_to_move_and_no_value(self):
        self.assertEqual(sorted(doctor.moved_keys(OLD)), sorted(f"`lead.{key}` to `{table}.{key}`" for table, keys in OLD_TABLE.items() for key in keys))
        self.assertEqual((doctor.moved_keys(SET), doctor.moved_keys({"lead": {"other": 1}})), ([], []))

    def test_it_warns_and_stays_green(self):
        with mock.patch("workshop.doctor._tools", return_value=[]), mock.patch("workshop.doctor._scanners", return_value=[]), mock.patch("workshop.doctor.unresolved", return_value=[]), \
                mock.patch("workshop.doctor._try", side_effect=lambda name, *_: doctor.Result(name, True)), mock.patch("workshop.doctor.models", return_value=[]):
            for cfg, notes in ((OLD, 1), (SET, 0)):
                found = [one for one in doctor.doctor(cfg | {"repos": {}}, launch=False) if one.name == "config tables"]
                self.assertEqual(([one.ok for one in found], [one.note.startswith("warning: ") for one in found]), ([True] * notes, [True] * notes))
                self.assertFalse([one for one in found if "Boss" in one.note or "1.5" in one.note])


class Pages(unittest.TestCase):
    def test_the_list_of_old_words_alone_has_the_old_table(self):
        pages = [REPO / "plugins/workshop/config.example.toml", *(path for folder in ("docs", "claude/skills", "plugins/workshop") for path in (REPO / folder).rglob("*.md"))]
        self.assertEqual([str(path.relative_to(REPO)) for path in pages if "[lead]" in path.read_text(encoding="utf-8")], ["docs/how-to/change-a-pipeline.md"])

    def test_the_example_has_each_key_under_its_new_table(self):
        text = (REPO / "plugins/workshop/config.example.toml").read_text(encoding="utf-8")
        for table, keys in OLD_TABLE.items():
            part = text.partition(f"\n# [{table}]\n")[2].partition("\n\n")[0]
            self.assertEqual(re.findall(r"^# (\w+) = ", part, re.MULTILINE), list(keys))


if __name__ == "__main__":
    unittest.main()
