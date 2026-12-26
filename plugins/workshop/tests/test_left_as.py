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
from workshop.store import FORMAT, Run, Store, run_from, write_json  # noqa: E402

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
FILES = ("boardview.py", "tick.py", "features/focus.py", "features/asks.py", "features/second_check.py")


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
                run = self.write(landed=landed, **shape)
                self.assertEqual((run.outcome, run.left_as, run.landed), (outcome, left_as, landed))
                self.store.save(run)
                first = self.path.read_bytes()
                self.assertEqual((self.on_disk()["landed"], self.on_disk()["landed_as"]), (landed, left_as))
                self.store.save(self.store.load("r", "7"))
                self.assertEqual(self.path.read_bytes(), first)

    def test_any_mix_of_fields_keeps_its_landed_through_a_load_and_a_save(self):
        for landed, mix in mixes(1311):
            run = self.write(landed=landed, **mix)
            self.assertEqual(run.landed, landed, mix)
            self.store.save(run)
            first = self.path.read_bytes()
            self.assertEqual(self.on_disk()["landed"], landed)
            self.store.save(self.store.load("r", "7"))
            self.assertEqual(self.path.read_bytes(), first)

    def test_a_talk_cut_off_after_it_set_its_place_is_still_open(self):
        for saved in ({"left_as": "queued"}, {"landed_as": "queued", "landed": ""}):
            with self.subTest(saved):
                run = self.write(preparing=True, state="working", **saved)
                self.assertEqual((run.left_as, run.landed, run.outcome, run.over, run.label), ("queued", "", "", False, "working"))
                self.store.save(run)
                self.assertEqual((self.on_disk()["landed"], self.on_disk()["landed_as"]), ("", "queued"))
                run = self.store.load("r", "7")
                run.conclude(run.left_as)
                self.assertEqual((run.landed, run.left_as, run.outcome), ("queued", "queued", "analysed"))

    def test_a_drop_after_the_talk_set_its_place_is_saved_as_dropped(self):
        run = self.write(preparing=True, state="working", left_as="queued")
        run.conclude("dropped")
        self.assertEqual((run.landed, run.left_as, run.outcome), ("dropped", "", "dropped"))

    def test_the_saved_landed_wins_over_the_saved_place(self):
        run = self.write(fixing=True, landed_as="green", landed="merged")
        self.assertEqual((run.landed, run.left_as, run.outcome), ("merged", "", "merged"))

    def test_a_reopened_run_keeps_no_place(self):
        run = self.write(fixing=True, landed="closed")
        run.reopen()
        self.assertEqual((run.landed, run.left_as, run.outcome, run.over), ("", "", "", False))

    def test_each_question_of_a_read_gets_the_answer_landed_gave(self):
        for landed, mix in mixes(1312):
            run = Run(**fields_of(landed=landed, **mix))
            self.assertEqual(new_answers(run), old_answers(run, landed), (landed, mix))

    def test_the_board_reads_each_value_as_it_did(self):
        for landed, shape, *_ in VALUES:
            with self.subTest(landed, shape=shape):
                run = Run(**fields_of(landed=landed, **shape))
                if landed in ("merged", "closed", "dropped"):
                    self.assertEqual(doing(run), landed)
                if landed:
                    self.assertEqual((run.label, run_style(run)), (landed, "dim"))
                    self.assertEqual(stage_state(run, [0])[0], "◐" if landed == "dropped" else "●")


def reads(tree):
    """Each line that reads `landed` of a run. `self.landed` and `self.landing.landed` belong to the board."""
    for node in ast.walk(tree):
        if isinstance(node, ast.Attribute) and node.attr == "landed" and isinstance(node.ctx, ast.Load) and ast.unparse(node.value) not in ("self", "self.landing"):
            yield node.lineno
        if isinstance(node, ast.Call) and getattr(node.func, "id", "") == "getattr" and isinstance(node.args[1], ast.Constant) and node.args[1].value == "landed":
            yield node.lineno


class NoRead(unittest.TestCase):
    def test_no_engine_or_board_file_reads_landed(self):
        paths = [*PLUGIN.glob("engine*.py"), *(PLUGIN / name for name in FILES)]
        self.assertEqual([(path.name, line) for path in paths for line in reads(ast.parse(path.read_text(encoding="utf-8")))], [], "read `over`, `how` or `left_as`")

    def test_a_new_read_is_caught(self):
        for line in ("if run.landed: pass", 'x = run.landed == "merged"', 'getattr(run, "landed")', "any(not r.landed for r in runs)"):
            with self.subTest(line):
                self.assertTrue(list(reads(ast.parse(line))))

    def test_landed_as_is_gone(self):
        for name in ("engine.py", "engine_planning.py"):
            self.assertNotIn("landed_as", (PLUGIN / name).read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
