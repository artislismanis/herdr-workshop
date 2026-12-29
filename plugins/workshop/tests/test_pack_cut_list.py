import isolation  # noqa: F401
import unittest

from test_pack import Repo, pack

NAMES = [f"step_{n:03}" for n in range(150)]
FOLDER = "src/main/java/com/example/billing/invoicing/application/service"
SOURCE = [f"plugins/workshop/workshop/part{n}.py" for n in range(8)]
LONG_SOURCE = [f"src/{'a' * 40}/part{n}.py" for n in range(8)]
CALLERS = [f"lib/{'b' * 40}/use{n}.py" for n in range(3)]


class CutList(Repo):
    def test_cut_callees_and_tests_are_listed_where_many_names_change(self):
        helpers = "".join(f"def help_{n:03}():\n    return 1\n\n\n" for n in range(150))
        steps = "".join(f"def {name}():\n    return help_{name[-3:]}()\n\n\n" for name in NAMES)
        users = "".join(f"def use_{name}():\n    return {name}()\n\n\n" for name in NAMES)
        tests = "".join(f"def test_{name}():\n    assert {name}()\n\n\n" for name in NAMES)
        self.base = self.commit({"app/steps.py": steps, "app/helpers.py": helpers, "app/users.py": users, "tests/test_steps.py": tests})
        text = self.built({"app/steps.py": steps.replace("()\n\n\n", "() + 1\n\n\n")}, cap=12_000)
        said = text.partition("\n## Cut by the cap\n")[2]
        self.assertIn("callees", said)
        self.assertIn("tests that name", said)


class LongPaths(unittest.TestCase):
    def test_long_source_paths_leave_the_other_lines_their_names(self):
        cut = [pack.Block(label, f"{FOLDER}/InvoiceSettlementService{n:02}.py", "x") for label in ("diff of", "changed functions") for n in range(12)]
        cut += [pack.Block("callers of `settle`", f"{FOLDER}/Caller.py", "x"), pack.Block("callees named `post`", f"{FOLDER}/Callee.py", "x")]
        said = pack.cut_list(cut)
        self.assertIn("Caller.py`", said)
        self.assertIn("Callee.py`", said)
        self.assertLessEqual(len(said), pack.CUT_ROOM)


class ManyLabels(unittest.TestCase):
    def test_many_callee_names_leave_the_source_files_on_their_lines(self):
        cut = [pack.Block(label, path, "x") for label in ("diff of", "changed functions") for path in SOURCE]
        cut += [pack.Block(f"callees named `helper{n}`", "lib/a.py", "x") for n in range(80)]
        said = pack.cut_list(cut)
        for label in ("diff of", "changed functions"):
            line = next(line for line in said.split("\n") if line.startswith(f"- {label}:") and ", in " in line)
            for path in SOURCE:
                self.assertIn(f"`{path}`", line, label)
        self.assertLessEqual(len(said), pack.CUT_ROOM)


class RoomForCallers(unittest.TestCase):
    def test_fewer_source_names_come_before_a_dropped_line(self):
        cut = [pack.Block(label, path, "x") for label in ("diff of", "changed functions") for path in LONG_SOURCE]
        cut += [pack.Block(f"callers of `f{n}`", path, "x") for n in range(8) for path in CALLERS]
        said = pack.cut_list(cut)
        for n in range(8):
            self.assertIn(f"- callers of `f{n}`:", said)
        self.assertLessEqual(len(said), pack.CUT_ROOM)


if __name__ == "__main__":
    unittest.main()
