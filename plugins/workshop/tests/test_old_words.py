"""A config, a pipeline and a saved file with an old word give what the new word gives: docs/how-to/change-a-pipeline.md, Old words."""

import isolation  # noqa: F401
import json
import os
import random
import re
import shutil
import tempfile
import tomllib
import unittest
from pathlib import Path
from unittest import mock

from workshop import autoapprove, doctor, findings as ledger, launch, pipeline, profiles, saved_names, share, stats
from workshop.engine_base import AFTER_MERGE_STEP, RESTACK_STEP
from workshop.pipeline import PipelineError, expand, validate
from workshop.review import findings
from workshop.store import FORMAT, Run, Store, read_jsonl

PLUGIN = Path(__file__).resolve().parents[1]
ROUNDS = 200
STILL_SAY_LANDED = {  # each file that keeps the word, and why
    "docs/reference/commands.md": "what a saved name held",
    "docs/reference/run-files.md": "the table of saved names",
    "plugins/workshop/workshop/saved_names.py": "the rows of the saved names",
    "plugins/workshop/workshop/store.py": "comments on the saved field of a run",
}
OLD_VALUE = re.compile(r"""(publish[ \t]*=[ \t]*["']ticket["'])|(\bact[ \t]*=.*["'](?:tickets|land)["'])|(auto_approve[ \t]*=.*["']ticket["'])|(\bpark[ \t]*=)""")


def folder(case):
    made = Path(tempfile.mkdtemp())
    case.addCleanup(shutil.rmtree, made)
    return made


def written(seed, old):
    """A pipeline as a file has it, in the old words where `old`. One seed makes the same pipeline both ways."""
    rand = random.Random(seed)
    tables = {}
    for n in range(rand.randint(1, 4)):
        table = {"prompt": "tasks.md", "fresh": True, "verdict": ["PASS", "NO"]}
        if rand.random() < 0.6:
            table["publish"] = rand.choice(("pr", "ticket" if old else "work_item"))
        if rand.random() < 0.6:
            table["then"] = {"NO": {"park" if old else "stop": rand.choice(("No.", "park", "ticket"))}}
        tables[f"s{n}"] = table
    return {"name": "x", "steps": list(tables), "step": tables}


def loaded(seed, old):
    return validate(expand(written(seed, old), "x"))


def as_old_code_read(step):
    """What the code before the rename did with a step: whether it posted on the work item, and the text it stopped with."""
    return step.get("publish") == "ticket", step.get("then", {}).get("NO", {}).get("park")


def as_read(step):
    return step.get("publish") == "work_item", step.get("then", {}).get("NO", {}).get("stop")


class OldAndNew(unittest.TestCase):
    def test_a_pipeline_runs_as_the_old_code_ran_it_in_either_words(self):
        for seed in range(ROUNDS):
            with self.subTest(seed=seed):
                old, new = loaded(seed, True), loaded(seed, False)
                self.assertEqual(old, new)
                self.assertEqual([as_read(step) for step in old["steps"]], [as_old_code_read(table) for table in written(seed, True)["step"].values()])

    def test_a_profile_cell_takes_either_words(self):
        def cell(publish, key):
            return profiles.build("S-low", {"step": {"tasks": {"publish": publish, "then": {"BLOCKED": {key: "No."}}}}})

        self.assertEqual(cell("ticket", "park"), cell("work_item", "stop"))

    def test_the_principal_gets_the_same_chores(self):
        rand = random.Random(1)
        for _ in range(ROUNDS):
            old = rand.choices(("fix", "merge", "resume", "tickets", "work_items", "land", "merge-finished"), k=rand.randint(0, 8))
            new = [{"tickets": "work_items", "land": "merge-finished"}.get(word, word) for word in old]
            with self.subTest(act=old):
                self.assertEqual((launch.bad_roles({"operator": {"act": old}}), launch.acts_of({"operator": {"act": old}})), ("", frozenset(new)))
                self.assertEqual(launch.acts_of({"operator": {"act": new}}), frozenset(new))

    def test_the_same_sources_are_switched_on_and_each_counts_once(self):
        rand = random.Random(1)
        for _ in range(ROUNDS):
            old = rand.choices(("ticket", "work_item", "deps", "docs"), k=rand.randint(0, 5))
            new = ["work_item" if word == "ticket" else word for word in old]
            with self.subTest(auto_approve=old):
                self.assertEqual(autoapprove.on("r", {"auto_approve": old}), list(dict.fromkeys(new)))
                self.assertEqual(autoapprove.on("r", {"auto_approve": new}), list(dict.fromkeys(new)))

    def test_reset_auto_takes_either_word(self):
        store = Store(folder(self))
        for word in ("ticket", "work_item"):
            autoapprove.reset(store, {"repos": {"r": {}}}, "r", word)
        self.assertEqual([event["source"] for event in store.history()], ["work_item", "work_item"])

    def test_a_wrong_value_still_fails_and_the_message_gives_new_words_alone(self):
        for value in ("tickets", ["made-up"], ["tickets", 1], True, [["tickets"]]):
            with self.subTest(act=value):
                said = launch.bad_roles({"operator": {"act": value}})
                self.assertIn("work_items", said)
                self.assertIn("merge-finished", said)
                self.assertNotRegex(said, r"\btickets\b|\bland\b")
        for value in ("ticket", ["made-up"], ["ticket", 1], True, [["ticket"]]):
            with self.subTest(auto_approve=value):
                said = autoapprove.bad("r", {"auto_approve": value})
                self.assertIn("work_item", said)
                self.assertNotRegex(said, r"\bticket\b")
                self.assertEqual(autoapprove.on("r", {"auto_approve": value}), [])

    def test_a_rule_with_both_keys_fails_and_names_its_step(self):
        table = {"prompt": "tasks.md", "verdict": ["NO"], "then": {"NO": {"park": "a", "stop": "b"}}}
        for rule in (table["then"]["NO"], dict(reversed(table["then"]["NO"].items()))):
            with self.assertRaisesRegex(PipelineError, r"x\.s\.then\.NO: a rule takes only"):
                validate(expand({"steps": ["s"], "step": {"s": table | {"then": {"NO": rule}}}}, "x"))

    def test_no_shipped_step_or_rule_has_an_old_word(self):
        steps = [*pipeline.blocks().values(), AFTER_MERGE_STEP, RESTACK_STEP]
        steps += [table for path in pipeline.SHIPPED.glob("*.toml") for table in tomllib.loads(path.read_text(encoding="utf-8")).get("step", {}).values()]
        self.assertEqual([step for step in steps if step.get("publish") == "ticket" or any("park" in rule for rule in step.get("then", {}).values())], [])

    def test_the_config_example_and_the_skill_give_no_old_value_to_write(self):
        for path in (PLUGIN / "config.example.toml", PLUGIN.parents[1] / "claude" / "skills" / "workshop-config" / "SKILL.md"):
            with self.subTest(file=path.name):
                self.assertEqual(OLD_VALUE.findall(path.read_text(encoding="utf-8")), [])

    def test_only_the_saved_names_still_say_landed(self):
        repo = PLUGIN.parents[1]
        files = [path for top in (PLUGIN / "workshop", repo / "docs") for path in top.rglob("*") if path.is_file() and "__pycache__" not in path.parts]
        self.assertEqual({str(path.relative_to(repo)) for path in files if b"landed" in path.read_bytes().lower()}, set(STILL_SAY_LANDED))

    def test_the_move_script_knows_each_old_word_the_code_reads(self):
        saved = tomllib.loads((PLUGIN.parents[1] / "scripts" / "rename" / "843-format-3.toml").read_text(encoding="utf-8"))["saved"]
        for key, words in pipeline.OLD_WORDS.items():
            for old, new in words.items():
                self.assertEqual(saved["config_values"][f"{key}={old}"], new)
        self.assertEqual(saved["config"], pipeline.OLD_RULE_KEYS)


class Traced(unittest.TestCase):
    def test_an_agent_prompted_before_the_update_is_logged_with_the_new_cause(self):
        for said in ("ticket", "`Ticket`.", "work item"):
            with self.subTest(said=said):
                [found] = findings(f"## Findings\n\n### F1 blocking: it breaks\n\nTraced to: {said}\n")
                self.assertEqual(found["cause"], "work item")


class Doctor(unittest.TestCase):
    CFG = {
        "operator": {"act": ["fix", "tickets", "land"]},
        "repos": {"a": {"auto_approve": ["ticket"], "profiles": {"S-low": {"step": {"tasks": {"publish": "ticket", "then": {"BLOCKED": {"park": "s3cret"}}}}}}}},
    }
    PLACES = (
        "`operator.act` from `tickets` to `work_items`",
        "`operator.act` from `land` to `merge-finished`",
        "`repos.a.auto_approve` from `ticket` to `work_item`",
        "`repos.a.profiles.S-low.step.tasks.publish` from `ticket` to `work_item`",
        "`repos.a.profiles.S-low.step.tasks.then.BLOCKED.park` to `stop`",
    )
    NEW = {
        "operator": {"act": ["work_items", "merge-finished"]},
        "repos": {"a": {"auto_approve": ["work_item"], "pipeline": "delivery", "profiles": {"S-low": {"step": {"tasks": {"publish": "work_item", "then": {"BLOCKED": {"stop": "park"}}}}}}}},
    }

    def test_each_old_value_in_the_config_has_its_place_and_new_word_and_no_other_text(self):
        self.assertEqual(list(doctor.old_words(self.CFG)), list(self.PLACES))
        self.assertEqual(list(doctor.old_words(self.NEW)), [])
        self.assertEqual(list(doctor.old_words({"operator": {"act": ["land", "merge-finished"]}})), ["`operator.act` from `land` to `merge-finished`"])

    def test_doctor_warns_of_the_config_and_stays_green(self):
        def check(cfg):
            cfg = cfg | {"repos": {"a": cfg["repos"]["a"] | {"path": "/nowhere"}}}
            with mock.patch("workshop.doctor.unresolved", return_value=[]), mock.patch("workshop.doctor._tools", return_value=[]), mock.patch("workshop.doctor.settings_check", return_value=doctor.Result("s", True)), mock.patch("workshop.doctor._try", side_effect=lambda name, *a: doctor.Result(name, True)), mock.patch("workshop.doctor._repo", return_value=[]), mock.patch("workshop.doctor.models", return_value=[]):
                return {result.name: result for result in doctor.doctor(cfg, launch=False)}

        found = check(self.CFG)
        self.assertEqual((found["config values"].ok, found["a auto_approve"].ok), (True, True))
        self.assertTrue(found["config values"].note.startswith("warning: "))
        for place in self.PLACES:
            self.assertIn(place, found["config values"].note)
        self.assertNotIn("s3cret", found["config values"].note)
        self.assertNotIn("config values", check(self.NEW))

    def test_doctor_warns_of_your_pipeline_files_and_the_repos(self):
        root = folder(self)
        yours, repo = root / "yours", root / "repo"
        files = [yours / "mine.toml", repo / ".workshop" / "pipelines" / "theirs.toml"]
        for file in files:
            file.parent.mkdir(parents=True)
            file.write_text('steps = ["s"]\n\n[step.s]\npublish = "ticket"\nthen.NO = { park = "s3cret" }\n')
        with mock.patch.dict(os.environ, {"WORKSHOP_PIPELINES": str(yours), "WORKSHOP_REPOS": str(root / "none")}):
            [found] = [result for result in doctor.old_steps("r", repo) if result.name == "r old words"]
            self.assertTrue(found.ok)
            for file in files:
                self.assertIn(f"`step.s.publish` from `ticket` to `work_item` in `{file}`", found.note)
                self.assertIn(f"`step.s.then.NO.park` to `stop` in `{file}`", found.note)
            self.assertNotIn("s3cret", found.note)
            for file in files:
                file.write_text('steps = ["s"]\n\n[step.s]\npublish = "work_item"\nthen.NO = { stop = "park" }\n')
            self.assertEqual(doctor.old_steps("r", repo), [])


class Saved(unittest.TestCase):
    def setUp(self):
        self.store = Store(folder(self))

    def test_a_run_comes_back_as_saved_and_holds_the_old_words_on_disk(self):
        for seed in range(ROUNDS // 4):
            with self.subTest(seed=seed):
                made = loaded(seed, False)
                self.store.save(Run("r", str(seed), "/r", "main", made))
                self.assertEqual(self.store.load("r", str(seed)).pipeline, made)
                saved = json.loads(self.store.path("r", str(seed)).read_text(encoding="utf-8"))["pipeline"]
                self.assertEqual([as_old_code_read(step) for step in saved["steps"]], [as_read(step) for step in made["steps"]])

    def test_a_findings_file_comes_back_as_saved_and_holds_the_old_word_on_disk(self):
        rand, path = random.Random(1), self.store.root / ledger.FILE
        for _ in range(ROUNDS // 4):
            made = {f"F{n}": {"summary": "work item"} | ({"cause": rand.choice((*ledger.FINDING_CAUSES, ledger.UNKNOWN))} if rand.random() < 0.8 else {}) for n in range(rand.randint(0, 5))}
            ledger.save(path, made)
            self.assertEqual(ledger.load(path), made)
            saved = json.loads(path.read_text(encoding="utf-8"))
            self.assertEqual([entry.get("cause") for entry in saved.values()], ["ticket" if entry.get("cause") == "work item" else entry.get("cause") for entry in made.values()])

    def test_an_event_comes_back_as_logged_and_holds_the_old_word_on_disk(self):
        rand = random.Random(1)
        for _ in range(ROUNDS // 4):
            source, causes = rand.choice(("work_item", "deps")), rand.sample(ledger.FINDING_CAUSES, rand.randint(1, 3))
            self.store.note("r", "1", "shadow", step="handover", verdict="asks", why=[], source=source)
            self.store.note("r", "1", "send_back_cause", source="ai-review", causes=causes)
            self.store.note("r", "1", "finding", step="ai-review", id="F1", kind="blocking", outcome="fixed", round=1, model="m", cause=causes[0])
            shadow, sent, found = self.store.history()[-3:]
            self.assertEqual((shadow["source"], sent["causes"], found["cause"]), (source, causes, causes[0]))
            shadow, sent, found = [json.loads(line) for line in (self.store.root / saved_names.EVENTS).read_text(encoding="utf-8").splitlines()[-3:]]
            old = ["ticket" if cause == "work item" else cause for cause in causes]
            self.assertEqual((shadow["source"], sent["causes"], found["cause"]), ({"work_item": "ticket"}.get(source, source), old, old[0]))

    def test_a_saved_copy_of_each_old_file_is_written_back_byte_for_byte(self):
        old_pipeline = {"name": "x", "steps": [{"id": "tasks", "kind": "agent", "prompt": "tasks.md", "publish": "ticket", "then": {"BLOCKED": {"park": "No."}}}]}
        path = self.store.path("r", "1")
        run = json.dumps({"format": FORMAT} | Run("r", "1", "/r", "main", old_pipeline).saved() | {"folder": str(path.with_suffix(""))}, indent=2).replace('"your_reviewed":', '"self_reviewed":').replace('"left_as":', '"landed_as":').replace('"end_word":', '"landed":')
        path.write_text(run, encoding="utf-8")
        self.store.save(self.store.load("r", "1"))
        self.assertEqual(path.read_text(encoding="utf-8"), run)

        kept = json.dumps({"F1": {"kind": "blocking", "cause": "ticket"}, "security:F1": {"kind": "note"}}, indent=2)
        path = self.store.root / ledger.FILE
        path.write_text(kept, encoding="utf-8")
        ledger.save(path, ledger.load(path))
        self.assertEqual(path.read_text(encoding="utf-8"), kept)

        lines = [
            '{"at": "2026-12-01T00:00:00Z", "type": "shadow", "repo": "r", "key": "1", "source": "ticket"}',
            '{"at": "2026-12-01T00:00:00Z", "type": "auto_reset", "repo": "r", "key": "auto_approve", "source": "ticket"}',
            '{"at": "2026-12-01T00:00:00Z", "type": "finding", "repo": "r", "key": "1", "cause": "ticket"}',
            '{"at": "2026-12-01T00:00:00Z", "type": "send_back_cause", "repo": "r", "key": "1", "source": "ai-review", "causes": ["ticket", "plan"]}',
        ]
        path = self.store.root / saved_names.EVENTS
        path.write_text("".join(f"{line}\n" for line in lines), encoding="utf-8")
        writer = saved_names.writer(saved_names.EVENTS)
        self.assertEqual([json.dumps(writer(event)) for event in read_jsonl(path)], lines)

    def test_a_findings_file_half_written_or_missing_means_nothing_is_known(self):
        path = self.store.root / ledger.FILE
        self.assertEqual(ledger.load(path), {})
        path.write_text('{"F1": {"cause": "tick', encoding="utf-8")
        self.assertEqual(ledger.load(path), {})

    def test_old_and_new_events_give_one_figure_not_two(self):
        def judged(key, source):
            return [{"at": "2026-12-05T00:00:00Z", "type": "claimed", "repo": "r", "key": key, "override": False, "restart": False},
                    {"at": "2026-12-05T00:00:00Z", "type": "shadow", "repo": "r", "key": key, "step": "handover", "verdict": "passes", "source": source, "head": "h"},
                    {"at": "2026-12-06T00:00:00Z", "type": "merged", "repo": "r", "key": key, "head": "h", "by": "me", "approved": True},
                    {"at": "2026-12-06T00:00:00Z", "type": "send_back_cause", "repo": "r", "key": key, "source": "ai-review", "causes": ["ticket" if source == "ticket" else "work item"]}]

        def figures(events):
            (self.store.root / saved_names.EVENTS).write_text("".join(f"{json.dumps(event)}\n" for event in events), encoding="utf-8")
            read = self.store.history()
            found = share.build(read, "", "2026-12-20", None, None)
            return found["shadow"], found["send_back_causes"], stats.stats(read)

        old = figures(judged("1", "ticket") + judged("2", "ticket"))
        both = figures(judged("1", "ticket") + judged("2", "work_item"))
        self.assertEqual(both, old)
        self.assertEqual([(row["source"], row["judged"]) for row in both[0]], [("work_item", 2)])
        self.assertEqual([(row["cause"], row["count"]) for row in both[1]], [("work item", 2)])


if __name__ == "__main__":
    unittest.main()
