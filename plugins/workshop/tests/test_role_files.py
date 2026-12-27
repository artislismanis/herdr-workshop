"""The files of the Operator and the Principal: new names in the code, old names and the same bytes on disk. docs/reference/run-files.md, The names in the saved files."""

import isolation  # noqa: F401
import json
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
        old = re.compile(r"""["'/](?:lead|wait-lead|lead-cost|lead-proposals)\.(?:json|lock)\b|lead-(?:cost|proposals)|wait-lead|/ ["']lead["']""")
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
    return unittest.TestSuite(one(name) for one in (Table, Folder, Proposals, Cost, Waits) for name in vars(one) if name.startswith("test_"))


if __name__ == "__main__":
    unittest.main()
