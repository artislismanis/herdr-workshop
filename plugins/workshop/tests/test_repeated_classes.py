import isolation  # noqa: F401
import importlib.util
import os
import random
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from types import ModuleType, SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parent))

from conftest import pytest_collection_modifyitems  # noqa: E402

HERE = Path(__file__).resolve().parent
OWN = """
import unittest


class Case(unittest.TestCase):
    def test_kept(self):
        pass

    def test_left(self):
        pass
"""
PICKY = OWN + """

def load_tests(loader, tests, pattern):
    return unittest.TestSuite([Case("test_kept")])
"""
IMPORTS = "from test_own import Case\n"
SUBCLASS = IMPORTS + """

class Sub(Case):
    pass
"""


def run_hook(items):
    told = []
    config = SimpleNamespace(hook=SimpleNamespace(pytest_deselected=lambda items: told.extend(items)))
    kept = list(items)
    pytest_collection_modifyitems(config, kept)
    return kept, told


class Rule(unittest.TestCase):
    def test_no_test_that_would_run_is_lost_and_none_repeats_its_own_file(self):
        dice = random.Random(1526)
        for trial in range(500):
            with self.subTest(trial=trial):
                modules = [ModuleType(f"m{number}") for number in range(3)]
                classes = [type(f"C{number}", (), {"__module__": dice.choice([*(module.__name__ for module in modules), "helpers"])}) for number in range(3)]
                every = [SimpleNamespace(module=module, cls=cls, name=name) for module in modules for cls in [*classes, None] for name in ("test_a", "test_b")]
                picked = {}
                for module in dice.sample(modules, dice.randint(0, 3)):
                    picked[module] = dice.sample([item for item in every if item.module is module and item.cls], dice.randint(0, 6))
                    suite = unittest.TestSuite()
                    suite._tests = [case(item) for item in picked[module]]
                    module.load_tests = lambda loader, tests, pattern, suite=suite: suite
                items = dice.sample(every, dice.randint(0, len(every)))

                kept, told = run_hook(items)

                would = [item for item in items if item.module not in picked or item in picked[item.module]]
                self.assertEqual(sorted(map(id, kept + told)), sorted(map(id, items)))
                for item in would:
                    if item.cls is None:
                        self.assertIn(item, kept)
                        continue
                    twins = [other for other in would if (other.cls, other.name) == (item.cls, item.name)]
                    at_home = [other for other in twins if other.cls.__module__ == other.module.__name__]
                    self.assertEqual([other for other in kept if (other.cls, other.name) == (item.cls, item.name)], at_home or twins)
                self.assertTrue(all(item in would for item in kept))


def case(item):
    """A stand-in for the `unittest` case that `load_tests` returns for an item."""
    made = item.cls()
    made._testMethodName = item.name
    return made


@unittest.skipUnless(importlib.util.find_spec("pytest"), "needs pytest, which CI has")
class Pytest(unittest.TestCase):
    """The hook under a real pytest, which also applies `-k` and `--deselect`."""

    def collected(self, *args, own=OWN, other=IMPORTS):
        root = Path(tempfile.mkdtemp())
        shutil.copy(HERE / "conftest.py", root)
        for name, text in (("pytest.ini", "[pytest]\n"), ("test_own.py", own), ("test_other.py", other)):
            (root / name).write_text(text, encoding="utf-8")
        env = {name: value for name, value in os.environ.items() if name != "PYTEST_ADDOPTS"}
        runs = [[]] + ([["-n", "2"]] if importlib.util.find_spec("xdist") else [])
        found = []
        for extra in runs:
            done = subprocess.run([sys.executable, "-m", "pytest", "-v", "-p", "no:cacheprovider", *extra, *args], cwd=root, env=env, capture_output=True, text=True)
            self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
            found.append(sorted({word for line in done.stdout.splitlines() if "PASSED" in line for word in line.split() if "::" in word}))
        self.assertEqual(found, found[:1] * len(runs))
        return found[0]

    def test_an_imported_class_runs_in_its_own_file_alone(self):
        self.assertEqual(self.collected(), ["test_own.py::Case::test_kept", "test_own.py::Case::test_left"])

    def test_a_class_whose_file_is_not_collected_runs_where_it_is_imported(self):
        self.assertEqual(self.collected("test_other.py"), ["test_other.py::Case::test_kept", "test_other.py::Case::test_left"])

    def test_a_test_load_tests_leaves_out_runs_where_it_is_imported(self):
        self.assertEqual(self.collected(own=PICKY), ["test_other.py::Case::test_left", "test_own.py::Case::test_kept"])

    def test_a_subclass_keeps_what_it_inherits(self):
        self.assertEqual(self.collected(other=SUBCLASS), ["test_other.py::Sub::test_kept", "test_other.py::Sub::test_left", "test_own.py::Case::test_kept", "test_own.py::Case::test_left"])

    def test_a_copy_taken_out_by_selection_does_not_count(self):
        both = ["test_other.py::Case::test_left", "test_own.py::Case::test_kept"]
        self.assertEqual(self.collected("--deselect", "test_own.py::Case::test_left"), both)
        self.assertEqual(self.collected("-k", "test_other"), ["test_other.py::Case::test_kept", "test_other.py::Case::test_left"])


if __name__ == "__main__":
    unittest.main()
