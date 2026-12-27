"""`left_as` and `outcome` say what `landed` said, and the saved `landed` comes from the two."""

import isolation  # noqa: F401
import ast
import json
import random
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from fakes import to_draft  # noqa: E402
from workshop.boardview import doing, run_style, stage_state  # noqa: E402
from workshop.store import FORMAT, RUN_FIELDS, Run, Store, run_from, write_json  # noqa: E402

PLUGIN = Path(__file__).resolve().parents[1] / "workshop"
ANALYSIS = {"name": "analysis", "steps": [{"id": "report", "kind": "agent", "prompt": "tasks.md"}]}
# Each saved `landed`, with a run that can hold it, then the outcome and `left_as` it loads as.
VALUES = [
    ("merged", {}, "merged", ""),
    ("closed", {}, "dropped", "closed"),
    ("dropped", {}, "dropped", ""),
    ("reviewed", {"reviewing": True, "independent": True}, "reviewed", ""),
    ("swept", {"sweeping": "learn"}, "swept", ""),
    ("done", {"pipeline": ANALYSIS}, "analysed", "done"),
    ("green", {"fixing": True}, "", "green"),
    ("queued", {"preparing": True}, "analysed", "queued"),
    ("designed", {"preparing": True}, "analysed", "designed"),
    ("prepared", {"preparing": True}, "analysed", "prepared"),
    ("scoped", {"preparing": True}, "analysed", "scoped"),
    ("paused", {}, "", "paused"),
    ("", {}, "", ""),
    ("", {"preparing": True, "state": "working", "left_as": "queued"}, "", "queued"),
    ("", {"preparing": True, "state": "working", "left_as": "designed"}, "", "designed"),
    ("", {"reviewing": True, "reviewed": "a", "posted": "a"}, "reviewed", ""),
    ("", {"replying": True, "replied": True}, "reviewed", ""),
    ("merged", {"reviewing": True, "reviewed": "a", "posted": "a"}, "reviewed", "merged"),
    ("closed", {"replying": True, "replied": True}, "reviewed", "closed"),
    ("dropped", {"replying": True, "replied": True, "outcome": "reviewed"}, "reviewed", "dropped"),
]


def fields_of(**fields):
    return {"repo": "r", "key": "7", "repo_path": "/", "base": "main", "pipeline": to_draft(), "state": "finished"} | fields


def mixes(seed):
    """Many runs that hold each value of `landed`, with the other fields mixed."""
    rng = random.Random(seed)
    for _ in range(2000):
        landed, shape, *_ = rng.choice(VALUES)
        names = ("fixing",) if "posted" in shape or "replied" in shape else ("preparing", "fixing", "independent")  # no second AI review ends by a post
        noise = {name: rng.random() < 0.5 for name in names} | {"deployed": rng.choice(("", "preprod", "prod")), "state": rng.choice(("working", "finished"))}
        yield landed, noise | shape


def over_as(run):
    """The word `landed` held: none for an open talk or a sent review, where `how` has one."""
    return run.how if run.over else ""


def old_answers(run, landed):
    """Each question the reads asked of `landed`, as they asked it."""
    talk = run.preparing and run.stands == "finished"
    return (bool(landed), landed == "merged", landed == "dropped", landed == "green", talk and landed == "queued", run.independent and landed == "reviewed", landed in ("closed", "dropped"), landed in ("merged", "closed"), landed in ("merged", "closed", "dropped"),
            landed in ("", "dropped"), landed not in ("", "designed"))


def new_answers(run):
    talk = run.preparing and run.stands == "finished"
    return (run.over, run.how == "merged", run.how == "dropped", run.left_as == "green", talk and run.left_as == "queued", run.independent and run.how == "reviewed", run.how in ("closed", "dropped"), run.how in ("merged", "closed"), run.how in ("merged", "closed", "dropped"),
            not run.over or run.how == "dropped", run.over and run.left_as != "designed")


class Saved(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.store = Store(Path(folder.name))
        self.path = self.store.path("r", "7")

    def write(self, **fields):
        write_json(self.path, {"format": FORMAT} | fields_of(**fields))
        return self.store.load("r", "7")

    def on_disk(self):
        return json.loads(self.path.read_text(encoding="utf-8"))

    def test_each_landed_loads_as_two_fields_saves_as_it_was_and_then_changes_no_byte(self):
        for landed, shape, outcome, left_as in VALUES:
            with self.subTest(landed, shape=shape):
                run = self.write(end_word=landed, **shape)
                self.assertEqual((run.outcome, run.left_as, over_as(run)), (outcome, left_as, landed))
                self.store.save(run)
                first = self.path.read_bytes()
                self.assertEqual((self.on_disk()["end_word"], self.on_disk()["left_as"]), (landed, left_as))
                self.store.save(self.store.load("r", "7"))
                self.assertEqual(self.path.read_bytes(), first)

    def test_any_mix_of_fields_keeps_its_landed_through_a_load_and_a_save(self):
        for landed, mix in mixes(1311):
            run = self.write(end_word=landed, **mix)
            self.assertEqual(over_as(run), landed, mix)
            self.store.save(run)
            first = self.path.read_bytes()
            self.assertEqual(self.on_disk()["end_word"], landed)
            self.store.save(self.store.load("r", "7"))
            self.assertEqual(self.path.read_bytes(), first)

    def test_a_talk_cut_off_after_it_set_its_place_is_still_open(self):
        for saved in ({"left_as": "queued"}, {"left_as": "queued", "end_word": ""}):
            with self.subTest(saved):
                run = self.write(preparing=True, state="working", **saved)
                self.assertEqual((run.left_as, run.outcome, run.over, run.label), ("queued", "", False, "working"))
                self.store.save(run)
                self.assertEqual((self.on_disk()["end_word"], self.on_disk()["left_as"]), ("", "queued"))
                run = self.store.load("r", "7")
                run.conclude(run.left_as)
                self.assertEqual((run.how, run.left_as, run.outcome), ("queued", "queued", "analysed"))

    def test_no_empty_or_null_landed_leaves_the_place_as_saved(self):
        for saved in ({}, {"end_word": ""}, {"end_word": None}):
            for fields, left_as, outcome in (({}, "", ""), ({"fixing": True, "left_as": "green"}, "green", ""), ({"preparing": True, "left_as": "queued"}, "queued", "analysed")):
                with self.subTest(saved, fields=fields):
                    run = self.write(**fields, **saved)
                    self.assertEqual((run.left_as, run.how, run.outcome), (left_as, left_as, outcome))
                    self.store.save(run)
                    self.assertEqual((self.on_disk()["end_word"], self.on_disk()["left_as"]), (left_as, left_as))

    def test_a_drop_after_the_talk_set_its_place_is_saved_as_dropped(self):
        run = self.write(preparing=True, state="working", left_as="queued")
        run.conclude("dropped")
        self.assertEqual((run.how, run.left_as, run.outcome), ("dropped", "", "dropped"))

    def test_the_saved_landed_wins_over_the_saved_place(self):
        run = self.write(fixing=True, left_as="green", end_word="merged")
        self.assertEqual((run.how, run.left_as, run.outcome), ("merged", "", "merged"))

    def test_a_reopened_run_keeps_no_place(self):
        run = self.write(fixing=True, end_word="closed")
        run.reopen()
        self.assertEqual((run.how, run.left_as, run.outcome, run.over), ("", "", "", False))

    def test_each_question_of_a_read_gets_the_answer_landed_gave(self):
        for landed, mix in mixes(1312):
            run = self.write(end_word=landed, **mix)
            self.assertEqual(new_answers(run), old_answers(run, landed), (landed, mix))

    def test_the_board_reads_each_value_as_it_did(self):
        for landed, shape, *_ in VALUES:
            with self.subTest(landed, shape=shape):
                run = self.write(end_word=landed, **shape)
                if landed in ("merged", "closed", "dropped"):
                    self.assertEqual(doing(run), landed)
                if landed:
                    self.assertEqual((run.label, run_style(run)), (landed, "dim"))
                    self.assertEqual(stage_state(run, [0])[0], "◐" if landed == "dropped" else "●")


def uses(tree):
    """Each line that reads or sets `landed` on a run, or `end_word`, which is empty after a load. `self.landed` and `self.landing.landed` belong to the board."""
    names = ("landed", "end_word")
    for node in ast.walk(tree):
        if isinstance(node, ast.Attribute) and node.attr in names and ast.unparse(node.value) not in ("self", "self.landing"):
            yield node.lineno
        if isinstance(node, ast.Call):
            called = getattr(node.func, "id", "")
            by_name = called in ("getattr", "setattr") and isinstance(node.args[1], ast.Constant) and node.args[1].value in names
            if by_name or called in ("Run", "replace") and any(k.arg in names for k in node.keywords):
                yield node.lineno


class NoUse(unittest.TestCase):
    def test_a_run_has_no_landed(self):
        self.assertFalse(hasattr(Run("r", "7", "/", "main", to_draft()), "landed"))
        self.assertNotIn("landed", RUN_FIELDS)
        with self.assertRaises(TypeError):
            Run(**fields_of(landed="merged"))

    def test_no_file_of_the_package_reads_or_sets_landed_on_a_run(self):
        paths = sorted(PLUGIN.rglob("*.py"))
        self.assertIn("store.py", [path.name for path in paths])
        self.assertEqual([(path.name, line) for path in paths for line in uses(ast.parse(path.read_text(encoding="utf-8")))], [], "use `over`, `how` or `left_as`")

    def test_a_new_use_is_caught(self):
        for line in (
            "if run.landed: pass", 'x = run.landed == "merged"', 'getattr(run, "landed")', "any(not r.landed for r in runs)", 'run.landed = "merged"', "run.stands, run.landed = how",
            'setattr(run, "landed", how)', "Run(landed=how)", "replace(run, landed=how)", "if run.end_word: pass", "replace(run, end_word=how)",
        ):
            with self.subTest(line):
                self.assertTrue(list(uses(ast.parse(line))))

    def test_landed_as_is_gone(self):
        for name in ("engine.py", "engine_planning.py"):
            self.assertNotIn("landed_as", (PLUGIN / name).read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
