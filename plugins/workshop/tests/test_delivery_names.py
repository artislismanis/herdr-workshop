"""The pipelines `delivery` and `delivery-solo`, and what their old names still do: docs/reference/pipelines.md, Pipelines."""

import isolation  # noqa: F401
import ast
import itertools
import json
import random
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "scripts"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import rename_words  # noqa: E402
import test_pipelines_whole as whole  # noqa: E402
from fakes import FakeSource, FakeThrottle, FakeTools  # noqa: E402
from test_prepare_sizes import own_folder  # noqa: E402
from workshop import launch, saved_names  # noqa: E402
from workshop.doctor import Result, _repo  # noqa: E402
from workshop.engine import CI_SETTLE, Engine  # noqa: E402
from workshop.pipeline import DELIVERIES, PipelineError, load  # noqa: E402
from workshop.profiles import CELLS, build, choose, shipped, table  # noqa: E402
from workshop.sources import for_key  # noqa: E402
from workshop.store import FORMAT, Run, Store  # noqa: E402

CODE = Path(launch.__file__).parent
TABLE = rename_words.TABLES / "841-pipelines.toml"
STEPS = '["tasks", "build", "qa", "proof", "ai-review", "pr-text", "open-pr", "ci", "copilot"]'
TOOLS = '["Bash", "Read", "Write", "Edit", "Agent", "Skill", "ToolSearch", "WebFetch", "WebSearch", "Monitor", "TaskStop"]'
# The two files as they were under the old names, for the tests that compare old and new.
OLD_FILES = {
    "ticket": f'work_item_stage = "Plan and Design"\nsteps = {STEPS}\n',
    "ticket-solo": f"""work_item_stage = "Plan and Design"
steps = {STEPS}

[step.tasks]
read_only = false
model = "opus"
effort = "medium"
tools = {TOOLS}

[step.build]
fresh = false
model = "opus"
effort = "medium"
tools = {TOOLS}
""",
}
TRIAL = {"model": "opus", "share": 50}
WITH_TRIAL = f"steps = {STEPS}\n[step.build]\ntrial = {{ model = \"opus\", share = 50 }}\n"


def ids(pipeline):
    return [step["id"] for step in pipeline["steps"]]


def by_id(pipeline):
    return {step["id"]: step for step in pipeline["steps"]}


def closed(code):
    """A piece of code with each bracket it leaves open closed, and each it closes opened."""
    pairs, opened, before = {"(": ")", "[": "]", "{": "}"}, [], ""
    for mark in code:
        if mark in pairs:
            opened.append(pairs[mark])
        elif mark in pairs.values() and (not opened or opened.pop() != mark):
            before = next(one for one, end in pairs.items() if end == mark) + before
    return before + code + "".join(reversed(opened))


class Own(unittest.TestCase):
    """One repo, `r`, with an empty folder for its own pipelines."""

    def setUp(self):
        self.own, self.path = own_folder(self), Path(tempfile.mkdtemp())
        (self.path / ".git").mkdir()

    def write(self, name, text):
        (self.own / f"{name}.toml").write_text(text, encoding="utf-8")

    def doctor(self, **repo):
        with mock.patch("workshop.doctor.source_check", return_value=Result("s", True)):
            return {result.name: result for result in _repo("r", {"path": str(self.path)} | repo, {}, [])}


class Shipped(Own):
    def test_each_pipeline_is_what_its_old_file_gave(self):
        for old, new in DELIVERIES.items():
            with self.subTest(old):
                self.write(f"old-{old}", OLD_FILES[old])
                self.assertEqual(load(new, repo="r"), load(f"old-{old}", repo="r") | {"name": new})
                self.assertEqual(load(old, repo="r"), load(new, repo="r"))

    def test_each_cell_and_generated_ones_are_what_the_old_files_gave(self):
        for old in DELIVERIES:
            self.write(f"old-{old}", OLD_FILES[old])
        pick = random.Random(1310)
        cells = [(name, cell) for name, cell in shipped().items()]
        for _ in range(200):
            cell = {"rounds": pick.randint(1, 5)} if pick.random() < 0.5 else {}
            cell |= {"drop": pick.sample(["copilot", "pr-text", "proof"], pick.randint(1, 3))} if pick.random() < 0.5 else {}
            cell |= {"insert": {"security": "ai-review"}} if pick.random() < 0.5 else {}
            cell |= {"step": {"ai-review": {"effort": pick.choice(("low", "high"))}}} if pick.random() < 0.5 else {}
            cells.append((pick.choice(CELLS), cell))
        for name, cell in cells:
            for old, new in DELIVERIES.items():
                if new == "delivery-solo" and "build" in cell.get("step", {}):  # its two steps share an agent, so a cell can't set one
                    continue
                with self.subTest(name=name, cell=cell, old=old):
                    was = build(name, cell | {"pipeline": f"old-{old}"}, repo="r") | {"name": new}
                    self.assertEqual(build(name, cell | {"pipeline": old}, repo="r"), was)
                    self.assertEqual(build(name, cell | {"pipeline": new}, repo="r"), was)
                    if new == "delivery":
                        self.assertEqual(build(name, cell, repo="r"), was)

    def test_no_module_has_an_old_name_as_its_default(self):
        for file in sorted(CODE.rglob("*.py")):
            for node in ast.walk(ast.parse(file.read_text(encoding="utf-8"))):
                pairs = zip(node.keys, node.values) if isinstance(node, ast.Dict) else [node.args[:2]] if isinstance(node, ast.Call) and len(node.args) > 1 else []
                for key, value in pairs:
                    if isinstance(key, ast.Constant) and key.value == "pipeline" and isinstance(value, ast.Constant):
                        self.assertNotIn(value.value, DELIVERIES, f"{file}:{node.lineno}")


class Config(Own):
    def test_an_old_name_loads_the_new_pipeline_wherever_the_config_has_it(self):
        for old, new in DELIVERIES.items():
            with self.subTest(old):
                sourced = {"path": str(self.path), "sources": [{"provider": "github", "prefix": "gh", "pipeline": old}]}
                for repo in ({"path": str(self.path), "pipeline": old}, for_key(sourced, "gh:7")):
                    self.assertEqual(launch.work_item_pipeline("r", repo), load(new))
                cell = table({"profiles": {"S-low": {"pipeline": old}}}, self.path, "r")["S-low"][1]
                self.assertEqual(cell, load(new))

    def test_doctor_stays_green_and_gives_the_new_name_with_its_place(self):
        for old, new in DELIVERIES.items():
            with self.subTest(old):
                found = self.doctor(pipeline=old, profiles={"S-low": {"pipeline": old}}, sources=[{"provider": "github", "pipeline": old}], auto_approve=["ticket"])
                note = found["r old pipeline names"]
                self.assertTrue(note.ok and found["r pipelines"].ok and found["r profiles"].ok)
                for place in ("pipeline", "profiles.S-low.pipeline", "sources[0].pipeline"):
                    self.assertIn(f"`repos.r.{place}` from `{old}` to `{new}`", note.note)
                self.assertNotIn("auto_approve", note.note)


class OwnFile(Own):
    def test_your_own_old_file_runs_by_default_and_under_the_new_name(self):
        self.write("ticket", WITH_TRIAL)
        self.write("ticket-solo", WITH_TRIAL)
        repo = {"path": str(self.path)}
        found = {"no pipeline": launch.work_item_pipeline("r", repo), "M-low": table({}, self.path, "r")["M-low"][1]}
        found |= {name: launch.work_item_pipeline("r", repo | {"pipeline": name}) for name in ("ticket", "delivery", "ticket-solo", "delivery-solo")}
        for where, pipeline in found.items():
            with self.subTest(where):
                self.assertEqual(by_id(pipeline)["build"]["trial"], TRIAL)
                self.assertEqual(pipeline["name"], "delivery-solo" if "solo" in where else "delivery")

    def test_a_name_inside_your_file_is_a_new_one_too(self):
        self.write("ticket", 'name = "ticket"\n' + WITH_TRIAL)
        self.assertEqual(load("delivery", repo="r")["name"], "delivery")

    def test_your_file_under_the_new_name_wins_and_doctor_still_warns_of_the_old_one(self):
        self.write("ticket", 'steps = ["build"]\n')
        self.write("delivery", 'steps = ["build", "open-pr"]\n')
        self.assertEqual(ids(launch.work_item_pipeline("r", {"path": str(self.path)})), ["build", "open-pr"])
        self.assertEqual(ids(build("M-low", {}, self.path, "r")), ["build", "open-pr"])
        found = self.doctor()
        self.assertIn(f"`{self.own / 'ticket.toml'}` to `delivery.toml`", found["r old pipeline names"].note)
        self.assertIn("delivery from yours for this repo", found["r pipelines"].note)

    def test_the_first_folder_with_either_name_wins_and_a_tie_goes_to_the_new_one(self):
        folders = [self.own, self.path / ".workshop" / "pipelines", self.own.parents[1] / "none"]  # in the order workshop looks
        for folder in folders:
            folder.mkdir(parents=True, exist_ok=True)
        for old, new in DELIVERIES.items():
            files = [folder / f"{name}.toml" for folder in folders for name in (new, old)]  # the first one there is the one that runs
            for there in itertools.product((False, True), repeat=len(files)):
                if not any(there):
                    continue
                with self.subTest(old, there=there):
                    for minutes, (file, has) in enumerate(zip(files, there), 1):
                        file.unlink(missing_ok=True)
                        if has:
                            file.write_text(f'steps = ["build"]\n[step.build]\nminutes = {minutes}\n', encoding="utf-8")
                    self.assertEqual(by_id(load(new, self.path, "r"))["build"]["minutes"], there.index(True) + 1)

    def test_your_gate_stays_when_the_repo_adds_a_file_under_the_new_name(self):
        shared = self.path / ".workshop" / "pipelines"
        shared.mkdir(parents=True)
        self.write("ticket", 'steps = ["tasks", "approve", "build"]\n')
        (shared / "delivery.toml").write_text('steps = ["tasks", "build"]\n', encoding="utf-8")
        self.assertIn("approve", ids(choose({}, "M", "low", self.path, "r")[2]))

    def test_doctor_says_to_rename_your_file_and_which_shipped_steps_it_lacks(self):
        for old, new in DELIVERIES.items():
            with self.subTest(old):
                self.write(old, 'steps = ["tasks", "build", "qa", "ai-review", "pr-text", "open-pr", "ci", "copilot"]\n')
                found = self.doctor(pipeline=new)
                self.assertIn(f"`{self.own / old}.toml` to `{new}.toml`", found["r old pipeline names"].note)
                self.assertIn(f"{old} pipeline has no `proof`", found["r pipeline steps"].note)
                self.assertEqual(found["r pipelines"].note, f"{old} from yours for this repo")

    def test_a_broken_file_of_yours_fails_by_name_and_never_falls_back(self):
        repo = {"path": str(self.path)}
        for text, said in (("steps = \n", str(self.own / "ticket.toml")), ('steps = ["nope"]\n', "^ticket: ")):
            self.write("ticket", text)
            for load_it in (lambda: launch.work_item_pipeline("r", repo), lambda: build("M-low", {}, self.path, "r")):
                with self.subTest(text), self.assertRaisesRegex(PipelineError, said):
                    load_it()
            self.assertFalse(self.doctor()["r pipelines"].ok)


class Saved(Own):
    def setUp(self):
        super().setUp()
        self.root = Path(tempfile.mkdtemp())
        self.store = Store(self.root / "state")

    def on_disk(self, key="1"):
        return json.loads(self.store.path("r", key).read_text(encoding="utf-8"))["pipeline"]

    def test_a_run_keeps_its_name_and_the_disk_keeps_the_old_one(self):
        self.write("ticket", 'name = "ticket"\n' + WITH_TRIAL)
        pick, olds = random.Random(1310), {new: old for old, new in DELIVERIES.items()}
        for _ in range(100):
            name = pick.choice([*DELIVERIES, *DELIVERIES.values(), "gated", "analysis"])
            made = load(name, repo="r" if pick.random() < 0.5 else "")
            self.store.save(Run("r", "1", "/r", "main", made))
            self.assertEqual(self.store.load("r", "1").pipeline, made)
            self.assertEqual(self.on_disk()["name"], olds.get(made["name"], made["name"]))
        self.assertEqual(json.loads(self.store.path("r", "1").read_text(encoding="utf-8"))["format"], FORMAT)
        self.assertEqual(FORMAT, 2)

    def test_a_pipeline_with_an_odd_name_or_none_loads_as_it_is(self):
        for odd in ({}, {"name": "mine"}, {"name": 7}, {"name": None}, {"name": ["ticket"]}):
            with self.subTest(odd):
                self.store.save(Run("r", "1", "/r", "main", odd | {"steps": []}))
                self.assertEqual(self.on_disk(), odd | {"steps": []})
                self.assertEqual(self.store.load("r", "1").pipeline, odd | {"steps": []})

    def test_a_saved_run_on_an_old_name_goes_on_to_finished(self):
        for old, new in DELIVERIES.items():
            with self.subTest(old):
                root, now = Path(tempfile.mkdtemp()), [1000.0]
                tools, source, self.store = FakeTools(root), FakeSource(), Store(root / "state")
                engine = Engine(tools, self.store, lambda run: source, FakeThrottle(), clock=lambda: now[0])
                engine.advance(engine.start("r", "DE-1", root, "main", load(new), source, commands={"qa": "make test"}))
                path = self.store.path("r", "DE-1")
                saved = json.loads(path.read_text(encoding="utf-8"))
                saved["pipeline"]["name"] = old  # as the code before the rename wrote it
                path.write_text(json.dumps(saved), encoding="utf-8")
                run = self.store.load("r", "DE-1")
                self.assertEqual(run.pipeline["name"], new)
                for _ in range(3 * len(run.pipeline["steps"])):
                    if run.stands == "finished":
                        break
                    whole.Whole.stand_in(self, engine, run)
                    now[0] += CI_SETTLE + 1
                    run = engine.advance(run)
                self.assertEqual((run.stands, run.reason), ("finished", ""))
                self.assertEqual(self.on_disk("DE-1")["name"], old)
                self.assertEqual([event["pipeline"] for event in self.store.events(run) if event["type"] == "finished"], [new])
                lines = [json.loads(line) for line in (self.store.root / saved_names.EVENTS).read_text(encoding="utf-8").splitlines()]
                self.assertEqual([line["pipeline"] for line in lines if line["type"] == "finished"], [old])


class Docs(unittest.TestCase):
    def test_each_line_with_an_old_name_says_that_it_is_old(self):
        root = CODE.parents[2]
        pages = [page for folder in ("docs/how-to", "docs/reference", "docs/explanation", "claude/skills", "plugins/workshop") for page in (root / folder).rglob("*.md")]
        lines = [(page.relative_to(root), line) for page in [*pages, root / "plugins/workshop/config.example.toml"] for line in page.read_text(encoding="utf-8").splitlines()]
        found = [(page, line) for page, line in lines if "ticket-solo" in line or "ticket.toml" in line]
        self.assertTrue(found)
        self.assertEqual([(str(page), line[:200]) for page, line in found if "old" not in line.split()], [])

    def test_one_line_lists_every_old_name_with_its_new_one(self):
        text = (CODE.parents[2] / "docs/reference/pipelines.md").read_text(encoding="utf-8")
        [line] = [line for line in text.splitlines() if "old names" in line and "`prepare-medium`" in line]
        for old, new in {**DELIVERIES, "prepare": "large", "prepare-medium": "medium"}.items():
            self.assertIn(f"`{old}` for `{new}`", line)


class Swap(unittest.TestCase):
    def test_a_second_swap_changes_nothing_and_other_uses_of_the_word_stay(self):
        tables, faults = rename_words.load([TABLE])
        self.assertEqual(faults, [])
        others = ['f(source="ticket")', '{"cause": "ticket"}', '["ticket", "docs"]', '{"publish": "ticket"}', '"ticket.json"']
        for one in others:
            self.assertEqual(rename_words.swap(f"x = {one}\n", True, tables), f"x = {one}\n")
        pick, phrases = random.Random(1310), [*tables["code"], *(repr(old) for old in tables["strings"])]
        for _ in range(200):
            text = "".join(f"x = {closed(pick.choice(phrases)) if pick.random() < 0.7 else pick.choice(others)}\n" for _ in range(5))
            once = rename_words.swap(text, True, tables)
            self.assertFalse([old for old in tables["code"] if closed(old) in once])
            self.assertEqual(rename_words.swap(once, True, tables), once)


if __name__ == "__main__":
    unittest.main()
