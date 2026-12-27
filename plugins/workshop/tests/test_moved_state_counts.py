"""What the saved files mean is the same after the move to format 3, and no old name in a setting is skipped: docs/reference/run-files.md, Names, paths and events in a move."""

import isolation  # noqa: F401
import copy
import json
import os
import random
import shutil
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import test_move_state as base
from test_move_state_roles import Roles
from workshop import autoapprove, launch, old_names, operator, pipeline, profiles
from workshop.features import audit, leftovers, question_guard
from workshop.stats import stats_data
from workshop.store import Store
from workshop.tools import own_folder_rules

DAY = 24 * 3600


class Meaning(Roles):
    def files_of(self, key="K-1"):
        return self.root / "runs" / f"shop--{key}"

    def test_a_look_at_a_plain_stop_and_one_at_the_cap_stay_what_they_were(self):
        for number in (1, 2):
            for key, plain in (("park", True), ("stop", False)):
                with self.subTest(number, key=key):
                    self.fresh()
                    self.write("runs/shop--K-1.json", base.run("K-1", "parked", reason="Why?"))
                    self.write("events.jsonl", [base.event("parked", reason="Why?")])
                    self.write("runs/shop--K-1/lead.json", {"question": "Why?", "answer": "", key: 1, "retried": []})
                    if number == 2:
                        self.first_move()
                    self.apply()
                    self.main("--apply")  # a second one changes nothing
                    seen = operator.seen_of(self.files_of())
                    self.assertEqual((seen.get("stop_count"), seen.get("stop"), "park" in seen), ((1, None, False) if plain else (None, 1, False)))
                    engine, run = SimpleNamespace(store=Store(self.root)), Store(self.root).load("shop", "K-1")
                    with mock.patch.object(operator, "stopped", return_value="Why?" if plain else "no"), mock.patch.object(operator, "capped", return_value="no" if plain else "Why?"):
                        self.assertTrue(operator.still(engine, run, seen))

    def test_who_sent_a_run_back_is_always_the_same_after_the_move(self):
        rng = random.Random(1315)
        for _ in range(40):
            who, step, number = rng.choice(("", "person", "principal")), rng.choice(("ai-review", "qa", "security", "")), rng.choice((1, 2))
            with self.subTest(who=who, step=step, number=number):
                self.fresh()
                self.write("runs/shop--K-1.json", base.run("K-1", "running", sent_back=step, sent_back_by=who, senders=[step] * bool(step)))
                self.write("runs/shop--K-1/ai-review.md", "## Findings\n")
                if number == 2:
                    self.first_move()
                self.apply()
                run = Store(self.root).load("shop", "K-1")
                self.assertEqual((run.sender, run.sender_who, run.sent_by(run.sender)), (step, who, [step] * bool(step)))
                self.assertTrue((self.files_of() / "ai-review.md").exists())

    def test_a_click_from_before_the_move_counts_and_a_used_or_lapsed_one_never_comes_back(self):
        kind = lambda word: {"kind": word, "ref": "shop/K-1", "title": "A", "rated": "", "stop": "", "card": "", "command": "queue", "words": "", "said": "Yes"}
        new = question_guard.file_of("work_item", "shop/K-1")
        old = new.replace("work_item-", "ticket-")
        for after in ("kept", "used", "lapsed"):
            with self.subTest(after):
                self.fresh()
                self.run_2()
                self.write(old, kind("ticket") | {"at": time.time() - 60})
                self.apply()
                self.assertFalse((self.root / old).exists())
                click = question_guard.saved(SimpleNamespace(store=Store(self.root), clock=time.time), "work_item", "shop/K-1")
                self.assertEqual(click.get("said"), "Yes")
                if after == "used":
                    (self.root / new).unlink()
                later = time.time() + (2 * DAY if after == "lapsed" else 0)
                with mock.patch.object(base.move_state.time, "time", lambda: later):
                    self.undo()
                self.assertEqual((self.root / old).exists(), after == "kept")

    def test_a_test_copy_is_still_known_as_one_an_agent_made(self):
        folder = Path(os.environ["HOME"]) / ".herdr/worktrees/test-copies"
        folder.mkdir(parents=True)
        (folder / "one.json").write_text(json.dumps({"agent": "shop--k-1", "session": "0" * 8, "repo": "shop", "ticket": "K-1"}), encoding="utf-8")
        self.run_2()
        self.apply()
        note = json.loads((folder / "one.json").read_text(encoding="utf-8"))
        self.assertEqual(note, {"agent": "shop--k-1", "session": "0" * 8, "repo": "shop", "work_item": "K-1"})
        self.assertEqual({*leftovers.NOTE}, {*note})

    def test_an_agent_that_resumes_after_the_move_is_refused_the_new_file_too(self):
        self.run_2()
        rule = "Edit(~/.local/state/workshop/runs/*/ticket.json)"
        self.write("agent-settings/builder.json", {"permissions": {"deny": [rule, "Bash(rm *)"]}})
        self.apply()
        deny = self.read("agent-settings/builder.json")["permissions"]["deny"]
        for tool in ("Edit", "Read"):
            self.assertIn(f"{tool}(~/.local/state/workshop/runs/*/work-item.json)", deny)
        self.assertIn("Bash(rm *)", deny)

    def test_an_agent_that_resumes_after_an_undo_is_refused_the_old_names_in_each_place(self):
        """From the rules of this version. The old workshop has `ticket.json` and `lead/` again."""
        self.run_2(worktree=str(tree := self.temp / "tree"))
        self.write("lead/CLAUDE.md", "")
        self.apply()
        rules = [*own_folder_rules(tree), "Bash(rm *)"]
        text = json.dumps({"permissions": {"deny": rules}})
        local = tree / ".claude/settings.local.json"
        local.parent.mkdir(parents=True)
        local.write_text(text, encoding="utf-8")
        self.write("agent-settings/builder.json", text)
        self.write("local-settings.json", {str(tree): {"wrote": text}})
        guarded = [rule for rule in rules if "workshop/principal" in rule or "/work-item.json" in rule]
        self.assertGreater(len(guarded), 20)
        olds = {rule.replace("workshop/principal", "workshop/lead").replace("/work-item.json", "/ticket.json") for rule in guarded}
        self.assertIn(f"{local}: gets the rules for the old names", self.main("--undo", str(self.last()))[1])
        self.assertEqual(local.read_text(encoding="utf-8"), text)  # the look alone writes nothing
        self.undo()
        self.assertTrue((self.root / "lead").is_dir())
        for place, found in (("agent-settings", self.read("agent-settings/builder.json")), ("the worktree", json.loads(local.read_text(encoding="utf-8"))), ("the kept copy", json.loads(self.read("local-settings.json")[str(tree)]["wrote"]))):
            with self.subTest(place):
                deny = found["permissions"]["deny"]
                self.assertEqual((olds - {*deny}, deny[:len(rules)]), (set(), rules))

    def test_an_undo_cut_off_after_any_write_ends_with_the_old_rules(self):
        def begun():
            self.fresh()
            shutil.rmtree(tree, ignore_errors=True)
            self.run_2(worktree=str(tree))
            self.apply()
            (tree / ".claude").mkdir(parents=True)
            (tree / ".claude/settings.local.json").write_text(json.dumps({"permissions": {"deny": ["Edit(~/.local/state/workshop/principal/**)"]}}), encoding="utf-8")
            return str(self.last())

        tree = self.temp / "tree"
        for stop in range(len(self.cut(None, "--undo", begun(), "--apply"))):
            with self.subTest(stop=stop):
                backup = begun()
                self.assertIsNone(self.cut(stop, "--undo", backup, "--apply"))
                self.assertEqual(self.main("--undo", backup, "--apply")[0], 0)
                deny = json.loads((tree / ".claude/settings.local.json").read_text(encoding="utf-8"))["permissions"]["deny"]
                self.assertEqual(deny, ["Edit(~/.local/state/workshop/principal/**)", "Edit(~/.local/state/workshop/lead/**)"])

    def test_the_decision_log_holds_over_a_move(self):
        self.write("runs/shop--K-1.json", base.run("K-1", "running"))
        entry = {"at": "2026-12-01T10:00:00Z", "repo": "shop", "key": "K-1", "type": "approved", "step": "implement"}
        audit.append(self.root, entry)
        before = {name: (self.root / name).read_bytes() for name in (audit.LOG, audit.RECORD)}
        self.apply()
        self.assertEqual({name: (self.root / name).read_bytes() for name in before}, before)
        audit.append(self.root, entry | {"step": "build"})
        self.assertEqual(audit.check(self.root), (2, []))

    def test_the_figures_are_those_of_a_log_written_with_the_new_names(self):
        """A log with old steps, old pipelines, both lines of a no, an answer after a stop and each look of the Operator."""
        steps = {"requirements": "interview-work-item-requirements", "design": "interview-work-item-design", "grill-plan": "interview-work-item", "draft-plan": "write-work-item"}
        old, new = [], []

        def line(was, now=None, **more):
            at = {"at": f"2026-12-01T10:00:{len(old):02}Z"}
            old.append(base.event(was, **more) | at)
            new.append(base.event(now or was, **more) | at)

        for name in steps:
            line("spent", step=name, model="m", usd=1.0, seconds=1.0, tokens_in=1, tokens_out=1, minutes=1.0)
            new[-1]["step"] = steps[name]
        line("lead_answered", "operator_answered", step="build", question="Q?", answer="A", rule="r")
        line("lead_left", "operator_left", step="build", question="Q?")
        line("lead_retried", "operator_retried", step="build", reason="x")
        line("lead_acted", "operator_acted", act="merge")
        line("landed", "ended", state="merged", pipeline="ticket")
        new[-1]["pipeline"] = "delivery"
        moved = base.moved_log(old)
        self.assertEqual([one["type"] for one in moved], [one["type"] for one in new])
        drop = lambda found: json.loads(json.dumps(found, default=str))
        self.assertEqual(drop(stats_data(moved, {})), drop(stats_data(new, {})))

    def test_a_log_in_either_format_ends_with_each_step_under_its_new_name(self):
        """An older workshop in format 2 can hold the step names of format 1 in its log."""
        tables = base.move_state.load(base.move_state.TABLES)
        steps = tables["steps"] | tables["agent_steps"]
        old = [base.event("step", step=name, state="done", seconds=60.0, minutes=1.0) | {"at": f"2026-12-01T10:00:{at:02}Z"} for at, name in enumerate(steps)]
        old += [base.event("scored", target=name, scorer="s", label="ok", score=1.0, passed=True, step_model="m", week="2026-W49") for name in steps]
        old += [base.event("spent", step=name, model="m", usd=1.0, seconds=1.0, tokens_in=1, tokens_out=1, minutes=1.0) for name in steps]
        new = [one | {key: steps[one[key]] for key in ("step", "target") if key in one} for one in old]
        for number in (1, 2):
            with self.subTest(number):
                moved = base.moved_log(old, number)
                self.assertEqual([(one.get("step"), one.get("target")) for one in moved], [(one.get("step"), one.get("target")) for one in new])
                self.assertEqual(json.dumps(stats_data(moved, {}), default=str), json.dumps(stats_data(new, {}), default=str))

    def test_the_test_time_of_an_old_step_is_under_its_new_name(self):
        moved = base.moved_log([base.event("tested", step="implement", minutes=2.0, calls=3)])
        self.assertEqual(stats_data(moved, {})["test_minutes_by_step"], {"build": {"minutes": 2.0, "calls": 3}})

    def test_a_step_of_your_own_under_an_old_name_keeps_it_in_the_log(self):
        self.write("runs/shop--K-1.json", {"format": 2, "repo": "shop", "key": "K-1", "state": "working", "pipeline": {"name": "mine", "steps": [{"id": "implement", "kind": "agent", "prompt": "mine.md"}]}})
        self.write("events.jsonl", [base.event("step", step="implement", state="done"), base.event("step", step="implement", state="done") | {"key": "K-2"}])
        self.write("moved.json", {"at": "2025-12-25T03:00:00Z", "backup": "before-move-20251225-030000"})
        self.apply()
        self.assertEqual([one["step"] for one in self.read("events.jsonl")], ["implement", "build"])


class Refused(unittest.TestCase):
    """An old name in a setting stops workshop with the new one. A rule that nobody reads would let a run go on where it had to stop."""

    def test_each_one_in_the_config_is_named_with_the_new_name(self):
        cases = {
            "`lead.act` to `operator.act`": {"lead": {"act": ["merge"]}},
            "`lead.name` to `principal.name`": {"lead": {"name": "x"}},
            "`[lead]` to `[operator]` or `[principal]`": {"lead": {}},
            "`operator.act` from `tickets` to `work_items`": {"operator": {"act": ["merge", "tickets"]}},
            "`repos.shop.auto_approve` from `ticket` to `work_item`": {"repos": {"shop": {"auto_approve": ["ticket"]}}},
        }
        for said, cfg in cases.items():
            with self.subTest(said):
                found = launch.bad_config(cfg)
                self.assertIn(said, found)
                self.assertIn("has old names", found)

    def test_a_rule_that_stops_under_its_old_name_is_refused(self):
        found = {"steps": ["build"], "step": {"build": {"then": {"FAILED": {"park": "It failed."}}}}}
        said = old_names.refusal("mine.toml", old_names.in_pipeline(found))
        self.assertIn("`step.build.then.FAILED.park` to `stop`", said)
        with self.assertRaises(pipeline.PipelineError):  # and where the search for old names has no table
            with mock.patch.object(old_names, "TABLES", Path("/none")):
                pipeline.validate({"name": "mine", "steps": [{"id": "build", "kind": "agent", "prompt": "build.md", "then": {"FAILED": {"park": "It failed."}}}]})

    def test_an_old_step_in_each_key_of_a_profile_cell_is_refused_with_the_new_name(self):
        """Without this a cell that drops an old review by name loads, and drops nothing."""
        for old, new in {"draft-plan": "write-work-item", "design": "interview-work-item-design"}.items():
            for key, value in {"steps": ["build", old], "drop": [old], "insert": {old: "build"}, "step": {old: {"model": "opus"}}}.items():
                with self.subTest(old, key=key), self.assertRaisesRegex(pipeline.PipelineError, f"profiles.M-low has old names. Change `{old}` to `{new}`"):
                    profiles.build("M-low", {key: value})
        with self.assertRaisesRegex(pipeline.PipelineError, "`independent-review` to `second-ai-review`"):
            profiles.build("M-low", {"drop": ["independent-review"]})

    def test_an_old_name_never_gives_more_power_with_or_without_the_tables(self):
        rng = random.Random(1315)
        for _ in range(100):
            words = rng.sample(["tickets", "land", "nope"], rng.randrange(1, 4)) + rng.sample(["merge", "fix"], rng.randrange(3))
            repo = {"auto_approve": rng.sample(["ticket", "plan"], rng.randrange(1, 3))}
            for tables in (old_names.TABLES, Path("/none")):
                with self.subTest(words=words, repo=repo, tables=tables), mock.patch.object(old_names, "TABLES", tables):
                    self.assertTrue(launch.bad_config({"operator": {"act": words}}) or launch.bad_roles({"operator": {"act": words}}))
                    if "ticket" in repo["auto_approve"]:
                        self.assertEqual(autoapprove.on("shop", copy.deepcopy(repo)), [])


if __name__ == "__main__":
    unittest.main()
