"""`[operator]` and `[principal]` in config.toml: docs/reference/config.md."""

import isolation  # noqa: F401
import json
import re
import unittest
from pathlib import Path
from unittest import mock

import test_cli
import test_workstream_lead
from workshop import acting_guard, followups, launch, tick, workstream_lead
from workshop.features import plan_clash, question_guard

SET = {
    "operator": {"enabled": True, "model": "m", "daily_usd": 1.5, "stops_usd": 2.5, "act": ["work_items", "merge"]},
    "principal": {"name": "Boss", "mcp": ["slack"], "allow": ["gh pr merge"], "block_questions": False, "remote_control": True, "first_use_trial": True, "short_start_trial": True},
}
REPO = Path(__file__).parents[3]


class Settings(unittest.TestCase):
    def test_a_fault_names_the_table_that_holds_it(self):
        faults = {"operator": ({"act": ["nope"]},), "principal": ({"name": ""}, {"block_questions": 1}, {"remote_control": "on"}, {"first_use_trial": "yes"}, {"short_start_trial": "on"})}
        for table, found in faults.items():
            self.assertEqual(launch.bad_roles({table: "x"}), f"{table} must be a table")
            for one in found:
                for cfg in ({table: one},):
                    with self.subTest(cfg=cfg):
                        holder = next(name for name, value in cfg.items() if value == one)
                        self.assertTrue(launch.bad_roles(cfg).startswith(f"{holder}.{next(iter(one))} must be "), launch.bad_roles(cfg))
        self.assertIn("operator.act must be", launch.bad_roles({"operator": {"act": ["tickets"]}}))

    def test_a_key_of_the_other_role_is_not_read(self):
        self.assertEqual(launch.bad_roles({"operator": {"name": 1, "block_questions": 1, "remote_control": 1}, "principal": {"act": ["nope"]}}), "")


class Readers(unittest.TestCase):
    """Each place that reads the settings gets the table of its role."""

    def both(self, read):
        for cfg in (SET,):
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
        for table in ("operator",):
            self.assertEqual(followups.consult(None, {table: {"enabled": False}}), [])  # with no engine, any read past this fails
        engine = mock.Mock()
        engine.store.files.return_value = Path("/nowhere")
        engine.tools.claude.return_value = {"result": ""}
        run = mock.Mock(repo="r", key="1")
        with mock.patch.object(followups, "open_work_items", return_value={}):
            for found in self.both(lambda cfg: followups.ask(engine, cfg, run, {})):
                self.assertEqual((found["failed"], engine.tools.claude.call_args.args[1]), ("", "m"))

    def test_the_guards_of_the_principal(self):
        self.assertEqual(list(self.both(lambda cfg: question_guard.before(mock.Mock(), cfg, {}))), [(0, "")])
        with mock.patch.object(acting_guard, "drives_itself", return_value="") as drives:
            for _ in self.both(lambda cfg: acting_guard.label_guard(json.dumps({"tool_input": {"command": "true"}}), cfg)):
                self.assertEqual(drives.call_args.args[-1], "Boss")


class Connectors(test_workstream_lead.Lead):
    def test_a_lead_opens_with_those_of_the_principal(self):
        self.on()
        given = []
        self.engine.tools.open_workstream_lead = lambda home, brief, servers, allow, label: given.append((servers, allow)) or ""
        for cfg in (SET,):
            workstream_lead.open_session(self.engine, test_workstream_lead.CFG | cfg, "DE-1")
        self.assertEqual(given, [(["slack"], ["gh pr merge"])])


class CommandLine(unittest.TestCase):
    setUp, run_main = test_cli.Cli.setUp, test_cli.Cli.run_main

    def test_the_principal_opens_with_its_own(self):
        new = '[operator]\nact = ["work_items"]\n[principal]\n{0}[repos]\n'
        for text in (new,):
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


class Pages(unittest.TestCase):
    def test_no_page_has_the_old_table(self):
        pages = [REPO / "plugins/workshop/config.example.toml", *(path for folder in ("docs", "claude/skills", "plugins/workshop") for path in (REPO / folder).rglob("*.md"))]
        self.assertEqual([str(path.relative_to(REPO)) for path in pages if "[lead]" in path.read_text(encoding="utf-8")], [])

    def test_the_example_has_each_key_under_its_new_table(self):
        text = (REPO / "plugins/workshop/config.example.toml").read_text(encoding="utf-8")
        for table, keys in {"operator": ("enabled", "model", "daily_usd", "stops_usd", "follow_ups_usd", "act"), "principal": ("name", "mcp", "allow", "block_questions", "remote_control", "first_use_trial", "short_start_trial")}.items():
            part = text.partition(f"\n# [{table}]\n")[2].partition("\n\n")[0]
            self.assertEqual(re.findall(r"^# (\w+) = ", part, re.MULTILINE), list(keys))


if __name__ == "__main__":
    unittest.main()
