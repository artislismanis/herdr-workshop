"""The saved `end_word` comes from `left_as` and `outcome`, and gives the two back."""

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
from workshop.store import FORMAT, Run, Store, run_from, write_json  # noqa: E402

PLUGIN = Path(__file__).resolve().parents[1] / "workshop"
ANALYSIS = {"name": "analysis", "steps": [{"id": "report", "kind": "agent", "prompt": "tasks.md"}]}
# Each saved `end_word`, with a run that can hold it, then the outcome and `left_as` it loads as.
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
    """Many runs that hold each value of `end_word`, with the other fields mixed."""
    rng = random.Random(seed)
    for _ in range(2000):
        word, shape, *_ = rng.choice(VALUES)
        names = ("fixing",) if "posted" in shape or "replied" in shape else ("preparing", "fixing", "independent")  # no second AI review ends by a post
        noise = {name: rng.random() < 0.5 for name in names} | {"deployed": rng.choice(("", "preprod", "prod")), "state": rng.choice(("working", "finished"))}
        yield word, noise | shape


def over_as(run):
    """The word a file has: none for an open talk or a sent review, where `how` has one."""
    return run.how if run.over else ""


def old_answers(run, word):
    """Each question the reads asked of the saved word, as they asked it."""
    talk = run.preparing and run.stands == "finished"
    return (bool(word), word == "merged", word == "dropped", word == "green", talk and word == "queued", run.independent and word == "reviewed", word in ("closed", "dropped"), word in ("merged", "closed"), word in ("merged", "closed", "dropped"),
            word in ("", "dropped"), word not in ("", "designed"))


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

    def test_each_word_loads_as_two_fields_saves_as_it_was_and_then_changes_no_byte(self):
        for word, shape, outcome, left_as in VALUES:
            with self.subTest(word, shape=shape):
                run = self.write(end_word=word, **shape)
                self.assertEqual((run.outcome, run.left_as, over_as(run)), (outcome, left_as, word))
                self.store.save(run)
                first = self.path.read_bytes()
                self.assertEqual((self.on_disk()["end_word"], self.on_disk()["left_as"]), (word, left_as))
                self.store.save(self.store.load("r", "7"))
                self.assertEqual(self.path.read_bytes(), first)

    def test_any_mix_of_fields_keeps_its_word_through_a_load_and_a_save(self):
        for word, mix in mixes(1311):
            run = self.write(end_word=word, **mix)
            self.assertEqual(over_as(run), word, mix)
            self.store.save(run)
            first = self.path.read_bytes()
            self.assertEqual(self.on_disk()["end_word"], word)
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

    def test_no_empty_or_null_word_leaves_the_place_as_saved(self):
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

    def test_the_saved_word_wins_over_the_saved_place(self):
        run = self.write(fixing=True, left_as="green", end_word="merged")
        self.assertEqual((run.how, run.left_as, run.outcome), ("merged", "", "merged"))

    def test_a_reopened_run_keeps_no_place(self):
        run = self.write(fixing=True, end_word="closed")
        run.reopen()
        self.assertEqual((run.how, run.left_as, run.outcome, run.over), ("", "", "", False))

    def test_each_question_of_a_read_gets_the_answer_the_word_gave(self):
        for word, mix in mixes(1312):
            run = self.write(end_word=word, **mix)
            self.assertEqual(new_answers(run), old_answers(run, word), (word, mix))

    def test_the_board_reads_each_value_as_it_did(self):
        for word, shape, *_ in VALUES:
            with self.subTest(word, shape=shape):
                run = self.write(end_word=word, **shape)
                if word in ("merged", "closed", "dropped"):
                    self.assertEqual(doing(run), word)
                if word:
                    self.assertEqual((run.label, run_style(run)), (word, "dim"))
                    self.assertEqual(stage_state(run, [0])[0], "◐" if word == "dropped" else "●")


def uses(tree):
    """Each line that reads or sets `end_word` on a run, which is empty after a load."""
    names = ("end_word",)
    for node in ast.walk(tree):
        if isinstance(node, ast.Attribute) and node.attr in names:
            yield node.lineno
        if isinstance(node, ast.Call):
            called = getattr(node.func, "id", "")
            by_name = called in ("getattr", "setattr") and isinstance(node.args[1], ast.Constant) and node.args[1].value in names
            if by_name or called in ("Run", "replace") and any(k.arg in names for k in node.keywords):
                yield node.lineno


class NoUse(unittest.TestCase):
    def test_no_file_of_the_package_reads_or_sets_it_on_a_run(self):
        paths = sorted(PLUGIN.rglob("*.py"))
        self.assertIn("store.py", [path.name for path in paths])
        self.assertEqual([(path.name, line) for path in paths for line in uses(ast.parse(path.read_text(encoding="utf-8")))], [], "use `over`, `how` or `left_as`")

    def test_a_new_use_is_caught(self):
        for line in (
            "if run.end_word: pass", 'x = run.end_word == "merged"', 'getattr(run, "end_word")', "any(not r.end_word for r in runs)", 'run.end_word = "merged"', "run.stands, run.end_word = how",
            'setattr(run, "end_word", how)', "Run(end_word=how)", "replace(run, end_word=how)",
        ):
            with self.subTest(line):
                self.assertTrue(list(uses(ast.parse(line))))


if __name__ == "__main__":
    unittest.main()
