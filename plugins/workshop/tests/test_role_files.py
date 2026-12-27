"""The files of the Operator and the Principal: new names in the code, old names and the same bytes on disk. docs/reference/run-files.md, The names in the saved files."""

import isolation  # noqa: F401
import json
import random
import re
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import test_operator
import test_principal_cost
import test_principal_wait
from workshop import acting, boardview, operator, publishers, saved_names, workstream_lead
from workshop.features import principal_cost
from workshop.store import Store

NAMES = {"principal": "lead", "operator.json": "lead.json", "operator-proposals.json": "lead-proposals.json", "principal-cost.json": "lead-cost.json", "wait-principal.json": "wait-lead.json"}
PACKAGE = Path(operator.__file__).parent


def as_written(data):
    return json.dumps(data, indent=2).encode()


class Table(unittest.TestCase):
    def test_each_new_name_maps_to_the_one_on_disk(self):
        self.assertEqual({new: saved_names.on_disk(new) for new in NAMES}, NAMES)

    def test_no_other_module_spells_an_old_one(self):
        old = re.compile(r"""(?<![\w-])lead(?:/|\.(?:json|lock)\b)|lead-(?:cost|proposals)|wait-lead|/ ["']lead["']""")
        found = [f"{path.relative_to(PACKAGE)}: {line.strip()}" for path in PACKAGE.rglob("*.py") if path.name != "saved_names.py" for line in path.read_text(encoding="utf-8").splitlines() if old.search(line)]
        self.assertEqual(found, [])

    def test_no_test_gives_the_code_an_old_one(self):
        old = re.compile(rf"""(?i:store)(?:\(.*?\))?\.(?:read|write|state_path)\(["'](?:{"|".join(map(re.escape, NAMES.values()))})["']""")
        found = [f"{path.name}: {line.strip()}" for path in Path(__file__).parent.glob("*.py") for line in path.read_text(encoding="utf-8").splitlines() if old.search(line)]
        self.assertEqual(found, [])


class Folder(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)

    def test_the_folder_of_the_principal_and_of_each_lead_stays_where_it_is(self):
        engine = SimpleNamespace(store=Store(self.root))
        self.assertEqual(engine.store.state_path("principal"), self.root / "lead")
        self.assertEqual(workstream_lead._home(engine, "r--7"), self.root / "lead" / "r--7")
        with mock.patch.object(acting, "sessions", return_value=[("s", str(self.root / "lead"))]):
            self.assertTrue(acting.in_principal_tab(self.root))

    def test_a_publisher_asks_for_the_principal_only_while_the_folder_is_missing(self):
        publisher = {"name": "artifact", "lead": True}
        self.assertIn("has never been opened here", publishers.warnings(publisher, self.root))
        (self.root / "lead").mkdir()
        (self.root / "lead" / "CLAUDE.md").write_text("", encoding="utf-8")
        self.assertEqual(publishers.warnings(publisher, self.root), "")

    def test_the_look_of_the_operator_has_the_old_name_and_bytes(self):
        operator.write(self.root, {"question": "Why?", "also_retried": ["qa:failed"]})
        self.assertEqual([path.name for path in self.root.iterdir()], ["lead.json"])
        self.assertEqual((self.root / "lead.json").read_bytes(), as_written({"question": "Why?", "retried": ["qa:failed"]}))
        self.assertEqual(operator.seen_of(self.root), {"question": "Why?", "retried": ["qa:failed"]})
        self.assertIn("lead.json", boardview.RUN_FILES)
        self.assertEqual(boardview.FILE_NOTES["lead.json"], "Operator's look")

    def test_a_missing_empty_or_cut_look_reads_as_none(self):
        self.assertEqual(operator.seen_of(self.root), {})
        for text in ("", '{"question": "x'):
            (self.root / "lead.json").write_text(text, encoding="utf-8")
            self.assertEqual(operator.seen_of(self.root), {})


class AnyValue(unittest.TestCase):
    """Each file and folder keeps its name and its bytes, with values from a fixed seed."""

    WORDS = ("lead", "principal", "operator.json", "lead.json", "ticket", "work_item", "landed", "type", "caf\u00e9", "a\nb", "\u2028", '"', "", "../x")

    def setUp(self):
        self.rand = random.Random(1314)

    def fresh(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        return Path(temp.name)

    def value(self, deep=3):
        pick = self.rand.choice
        if not deep or self.rand.random() < 0.3:
            return pick([*self.WORDS, 0, -1, 1.5, 10**18, None, True, [], {}])
        return self.held(deep) if self.rand.random() < 0.6 else [self.value(deep - 1) for _ in range(self.rand.randint(1, 3))]

    def held(self, deep=3):
        return {word: self.value(deep - 1) for word in self.rand.sample(self.WORDS, self.rand.randint(0, 5))}

    def on_disk(self, root):
        return {str(path.relative_to(root)): path.read_bytes() for path in root.rglob("*") if path.is_file()}

    def test_a_state_file_keeps_its_name_and_bytes_and_reads_back_the_same(self):
        for n in range(200):
            root = self.fresh()
            files = {name: self.held() for name in (operator.PROPOSED, principal_cost.STATE, "wait-principal.json")}
            for name, data in files.items():
                Store(root).write(name, data)
            self.assertEqual(self.on_disk(root), {NAMES[name]: as_written(data) for name, data in files.items()}, n)
            self.assertEqual({name: Store(root).read(name) for name in files}, files, n)

    def test_a_look_of_the_operator_keeps_its_name_and_bytes_and_reads_back_the_same(self):
        for n in range(200):
            root, seen = self.fresh(), self.held()
            retried = [f"{self.rand.choice(self.WORDS)}:{self.rand.choice(self.WORDS)}" for _ in range(self.rand.randint(0, 3))]
            whole = seen | {"retried": retried}
            operator.write(root, seen | {"also_retried": retried})
            self.assertEqual(self.on_disk(root), {"lead.json": as_written(whole)}, n)
            self.assertEqual(operator.seen_of(root), whole, n)

    def test_the_wait_and_the_home_of_each_lead_keep_their_place(self):
        root = self.fresh()
        engine = SimpleNamespace(store=Store(root))
        for _ in range(200):
            name = "".join(self.rand.choices("ab7-_.", k=self.rand.randint(1, 8))) + "--" + self.rand.choice(("lead", "principal", "DE-1"))
            self.assertEqual(workstream_lead._home(engine, name), root / "lead" / name)
            self.assertEqual(engine.store.state_path(f"wait-{name}.json"), root / f"wait-{name}.json")


class Proposals(test_operator.Case):
    def test_they_are_read_from_and_written_to_the_old_file(self):
        old = {"looked": 1.0, "proposals": [{"number": 1, "state": "pending", "line": "- Say yes."}]}
        (self.engine.store.root / "lead-proposals.json").write_bytes(as_written(old))
        self.assertEqual(operator.pending(self.engine), old["proposals"])
        self.engine.store.write(operator.PROPOSED, self.engine.store.read(operator.PROPOSED))
        self.assertEqual((self.engine.store.root / "lead-proposals.json").read_bytes(), as_written(old))
        self.assertFalse((self.engine.store.root / operator.PROPOSED).exists())


class Cost(test_principal_cost.Collected):
    def test_the_figure_goes_on_from_the_old_file(self):
        path = self.engine.store.root / "lead-cost.json"
        path.write_bytes(as_written({"at": self.now, "seen": ["old"]}))
        self.turn("a")
        self.collect()
        self.assertEqual([one["turns"] for one in self.logged()], [1])
        self.assertEqual(path.read_bytes(), as_written({"at": self.now, "seen": ["a", "old"]}))
        self.assertFalse((path.parent / principal_cost.STATE).exists())


class Waits(test_principal_wait.Wait):
    def test_the_wait_goes_on_from_the_count_in_the_old_file(self):
        self.fake = []
        self.waiting("7", "An old question")
        read = len((self.store.root / "events.jsonl").read_text(encoding="utf-8").splitlines())
        (self.store.root / "wait-lead.json").write_bytes(as_written({"read": read, "looked": self.now, "told": {}}))
        self.ends()
        self.assertEqual(self.wait(), "The end")
        self.assertGreaterEqual(json.loads((self.store.root / "wait-lead.json").read_text(encoding="utf-8"))["read"], read)
        self.assertFalse((self.store.root / "wait-principal.json").exists())


def load_tests(loader, tests, pattern):
    """Only the tests written here, as each class also takes in those of the one it builds on."""
    return unittest.TestSuite(one(name) for one in (Table, Folder, AnyValue, Proposals, Cost, Waits) for name in vars(one) if name.startswith("test_"))


if __name__ == "__main__":
    unittest.main()
