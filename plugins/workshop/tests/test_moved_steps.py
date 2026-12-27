"""A run part way through one of the four old agent steps, once `scripts/move_state.py` moved its file: docs/reference/run-files.md, Names, paths and events in a move."""

import isolation  # noqa: F401
import copy
import json
import os
import random
import re
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from test_move_state import move_state
from test_work_item import BOTH, Talk
from workshop.pipeline import blocks, expand, shipped
from workshop.store import Run, run_from

PLUGIN = Path(__file__).resolve().parents[1]
CUT_SAID = "The usage limit cut off the last session on this step."
NEW = {"requirements": "interview-work-item-requirements", "design": "interview-work-item-design", "grill-plan": "interview-work-item", "draft-plan": "write-work-item"}
PARTS = {"requirements": ["requirements"], "design": ["design"], "grill-plan": BOTH, "draft-plan": BOTH}
# The settings each old step had in steps.toml, which a saved run of it holds.
TOOLS = ["Bash", "Read", "Write", "Agent", "Skill", "ToolSearch", "WebFetch", "WebSearch", "Monitor", "TaskStop"]
TALK = {"kind": "agent", "interactive": True, "fresh": True, "read_only": True, "tools": [*TOOLS, "AskUserQuestion"], "effort": "medium", "verdict": ["READY"]}
DESIGNS = {"stage": "Design", "section": "Design", "label": "designed", "queues": True}
OLD = {
    "requirements": TALK | {"stage": "Plan", "prompt": "grill-requirements.md", "model": "opus", "section": "Requirements", "label": "planned"},
    "design": TALK | DESIGNS | {"prompt": "grill-design.md", "model": "opus"},
    "grill-plan": TALK | DESIGNS | {"prompt": "grill-plan.md", "model": "sonnet"},
    "draft-plan": TALK | DESIGNS | {"prompt": "draft-plan.md", "model": "sonnet", "tools": TOOLS, "verdict": ["READY", "TALK", "TALK_LARGE"]},
}
NAMES = move_state.Names(Path("/no-state"), move_state.load(move_state.TABLES))


def saved_step(old, **changes):
    return {"id": old} | OLD[old] | changes


def moved(data):
    """This run file of format 2, as the script leaves it."""
    return NAMES.moved("runs/r--7.json", data, 2)


def as_format_2(run):
    """The file an older workshop saved for this run. The fields the move renames are empty here, or renamed by the caller."""
    saved = run.saved()
    return saved | {"format": 2, "sent_back": saved.pop("sender"), "sent_back_by": saved.pop("sender_who")}


def loaded(steps, **fields):
    run = Run("r", "7", "/", "main", {"name": "mine", "steps": copy.deepcopy(steps)}, **fields)
    return run_from(moved(json.dumps(as_format_2(run)).encode()).decode(), Path("r--7.json"))


class OldRuns(Talk):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        for step in OLD.values():
            (Path(folder.name) / step["prompt"]).write_text("Talk it over.\n", encoding="utf-8")
        patcher = mock.patch.dict(os.environ, {"WORKSHOP_PROMPTS": folder.name})
        patcher.start()
        self.addCleanup(patcher.stop)
        super().setUp()

    def begun(self, old):
        self.fresh()
        return self.start({"name": "mine", "steps": [saved_step(old), *expand({"steps": ["queue"]}, "mine")["steps"]]}, until=2)

    def move(self):
        """Moves the saved run from format 2, and loads it."""
        file = self.engine.store.path("r", "prep-7")
        file.write_bytes(moved(json.dumps(as_format_2(self.engine.store.load("r", "prep-7"))).encode()))
        return self.engine.store.load("r", "prep-7")

    def test_each_old_run_loads_at_the_new_step_takes_your_yes_and_moves_on(self):
        for old, section, label in (("requirements", "Requirements", "planned"), ("design", "Design", "designed"), ("grill-plan", "Design", "designed"), ("draft-plan", "Design", "designed")):
            with self.subTest(old):
                agent = self.begun(old).step_agent
                run = self.move()
                step = run.current
                self.assertEqual((step["id"], step["parts"], step["model"], step["output"], run.step_agent), (NEW[old], PARTS[old], OLD[old]["model"], f"{old}.md", agent))
                self.assertTrue(shipped(step["prompt"]))
                (self.engine.store.files(run) / f"{old}.md").write_text("### What\n\nA thing.\n\nQUEUE: hold\nVERDICT: READY\n", encoding="utf-8")  # as its agent was told to
                self.tools.statuses[agent] = "idle"
                run = self.engine.advance(run)
                self.assertTrue(self.work_item.text.startswith(f"## {section}\n\n### What"), self.work_item.text)
                self.assertEqual((self.work_item.tags, run.stands, run.current["id"]), ([label], "working", "queue"))

    def test_an_old_draft_that_ends_in_a_talk_goes_on_to_the_same_one(self):
        for verdict, talk, covers in (("TALK", "interview-work-item", BOTH), ("TALK_LARGE", "interview-work-item-requirements", ["requirements"])):
            with self.subTest(verdict):
                self.begun("draft-plan")
                run = self.move()
                (self.engine.store.files(run) / "draft.md").write_text("### Summary\n\nA draft.\n", encoding="utf-8")
                run = self.agree(run, f"VERDICT: {verdict}\n")
                self.assertEqual((run.stands, run.current["id"], run.current["parts"]), ("working", talk, covers))
                self.untouched()

    def test_a_new_session_the_usage_limit_owes_the_step_still_hears_why(self):
        for old in OLD:
            with self.subTest(old):
                run = self.begun(old)
                self.tools.hit_limit, self.tools.statuses[run.step_agent] = True, "blocked"
                self.engine._stop_run(run, "Stopped for the test.", "broken")
                self.engine.save(run)
                self.engine.throttle.held = "The weekly limit holds steps."
                self.engine.retry(run)
                run = self.engine.store.load("r", "prep-7")
                self.assertEqual((run.current["id"], run.phase, run.limit_cut["replace"]), (old, "", old))
                self.tools.hit_limit, self.engine.throttle.held = False, ""
                run = self.engine.advance(self.move())
                self.assertEqual((run.current["id"], run.phase), (NEW[old], "prompted"))
                sent = max(self.engine.store.files(run).glob(f"prompt-{NEW[old]}-*.md"))
                self.assertIn(CUT_SAID, sent.read_text(encoding="utf-8"))


class SavedNames(unittest.TestCase):
    def test_every_field_that_names_a_step_moves_with_it(self):
        other = {"id": "approve", "kind": "gate", "report": "design", "then": {"REJECTED": {"goto": "design", "max": 2, "last": "design"}}}
        run = loaded(
            [saved_step("design"), other],
            loops={"design": 1, "design#": 2, "design@": 3, "rework#": 1}, ran=["design"], last=["design", "READY"], sender="design", senders=["design", "qa"], reworking=["approve", "design", "1"],
            reads={"design": ["t", "PASS"]}, seen_by={"design": "t"}, passed={"design": ["t", "h"]}, denied_step={"design": ["design"]}, arms={"design": {"arm": "trial"}}, model_refused={"design": "no"}, off_trial={"design": 1},
            send_backs={"design": 1}, ruled={"design:missing": 1}, rungs={"design": {"event": {"by": "design"}}}, premises={"design": [{"sender": "design qa", "premise": "design"}]}, diagnosis={"design": "asked"},
            note={"step": "design", "by": "design"}, noted={"by": "design", "text": "design"}, told="design", cut_step="design", cut_report="design", unvetted="design", restarted=["design", "missing", "why"], limit_cut={"window": "weekly", "replace": "design"},
            prompted_with=["fix.md", "design", "/runs/r--7/design.md"], premise_round=["fix.md", "design"], rules_from=["/w", 1.0, "design", "h"], reason="design", files_planned=["design"],
        )
        new = "interview-work-item-design"
        step, gate = run.pipeline["steps"]
        self.assertEqual((step["id"], step["parts"], gate["report"], gate["then"]["REJECTED"]), (new, ["design"], new, {"goto": new, "max": 2, "last": new}))
        self.assertEqual(run.loops, {new: 1, f"{new}#": 2, f"{new}@": 3, "rework#": 1})
        self.assertEqual((run.ran, run.last, run.sender, run.senders, run.reworking), ([new], [new, "READY"], new, [new, "qa"], ["approve", new, "1"]))
        for name in ("reads", "seen_by", "passed", "denied_step", "arms", "model_refused", "off_trial", "send_backs", "rungs", "premises", "diagnosis"):
            with self.subTest(name):
                self.assertEqual(list(getattr(run, name)), [new])
        self.assertEqual((run.ruled, run.denied_step[new], run.rungs[new]["event"]["by"]), ({f"{new}:missing": 1}, ["design"], new))
        self.assertEqual((run.premises[new], run.note, run.noted), ([{"sender": f"{new} qa", "premise": "design"}], {"step": new, "by": new}, {"by": new, "text": "design"}))
        self.assertEqual((run.told, run.cut_step, run.cut_report, run.unvetted, run.restarted), (new, new, new, new, [new, "missing", "why"]))
        self.assertEqual(run.limit_cut, {"window": "weekly", "replace": new})
        self.assertEqual((run.prompted_with, run.premise_round, run.rules_from), (["fix.md", new, "/runs/r--7/design.md"], ["fix.md", new], ["/w", 1.0, new, "h"]))
        self.assertEqual((run.reason, run.files_planned, step["output"]), ("design", ["design"], "design.md"))  # no step names these

    def test_a_moved_run_has_no_old_step_left_for_a_second_look_to_find(self):
        rand = random.Random(1301)
        ids = [*OLD, *NEW.values(), "build"]
        for _ in range(300):
            steps = []
            for id in rand.sample(ids, rand.randint(1, 5)):
                kind = rand.choice(["agent", "agent", "gate", "command"])
                step = saved_step(id) if id in OLD and kind == "agent" else {"id": id, "kind": kind, "prompt": "mine.md"}
                if rand.random() < 0.5:
                    step["then"] = {"FAILED": {"goto": rand.choice(ids), "max": 1}}
                steps.append(step)
            kept = [*map(rand.choice, NEW.items()), "build"]  # a run counts a step under one of its names
            fields = {
                "loops": {rand.choice(kept) + rand.choice(["", "#", "@"]): 1 for _ in range(3)}, "ran": rand.sample(kept, 2), "last": [rand.choice(kept), "READY"], "sender": rand.choice(kept),
                "premises": {rand.choice(kept): [{"sender": f"{rand.choice(kept)} {rand.choice(kept)}", "premise": "x"}]}, "reads": {rand.choice(kept): ["t", "PASS"]},
            }
            with self.subTest(steps=[(s["id"], s["kind"]) for s in steps], fields=fields):
                once = loaded(steps, **fields).saved()
                self.assertEqual(NAMES.agent_steps(copy.deepcopy(once)), once)

    def test_beside_its_replacement_an_old_step_keeps_its_name(self):
        for old, new in NEW.items():
            with self.subTest(old):
                run = loaded([saved_step(old), {"id": new, "kind": "agent", "prompt": "mine.md"}], loops={old: 1}, ran=[old])
                step = run.pipeline["steps"][0]
                self.assertEqual((step["id"], step["prompt"], step["parts"], step["model"]), (old, blocks()[new.removesuffix(f"-{old}")]["prompt"], PARTS[old], OLD[old]["model"]))
                self.assertEqual((run.loops, run.ran), ({old: 1}, [old]))

    def test_a_gate_or_command_under_an_old_name_stays_as_it_is(self):
        for old in ("design", "requirements"):
            for step in ({"id": old, "kind": "gate", "report": "build"}, {"id": old, "kind": "command", "verdict": ["PASS", "FAILED"]}):
                with self.subTest(old, kind=step["kind"]):
                    run = loaded([{"id": "build", "kind": "agent", "prompt": "build.md"}, step], loops={old: 1}, ran=[old])
                    self.assertEqual((run.pipeline["steps"][1], run.loops, run.ran), (step, {old: 1}, [old]))


class NoneShipped(unittest.TestCase):
    def test_no_old_step_or_prompt_ships(self):
        self.assertFalse(set(OLD) & set(blocks()))
        for old in OLD:
            with self.subTest(old):
                self.assertFalse(shipped(OLD[old]["prompt"]))

    def test_no_step_is_named_with_a_word_for_self_review(self):
        docs = PLUGIN.parents[1] / "docs"
        files = [PLUGIN / "steps.toml", PLUGIN / "workshop" / "stats.py", PLUGIN / "workshop" / "share.py", *(PLUGIN / "pipelines").glob("*.toml"), *(PLUGIN / "workshop" / "prompts").glob("*.md"), *docs.rglob("*.md")]
        # `self-reviewed`, the saved `self_reviewed` and a saved prompt's name are no step's name.
        named = re.compile(r"(?<!prompt-)self[-_]review(?!ed)|independent[-_]review(?!er)|\bimplement\b")
        self.assertEqual([(file.name, found[0]) for file in files for found in named.finditer(file.read_text(encoding="utf-8"))], [])


if __name__ == "__main__":
    unittest.main()
