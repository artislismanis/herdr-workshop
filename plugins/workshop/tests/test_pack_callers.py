import isolation  # noqa: F401
import unittest

from test_pack import CHANGE, Repo, section

CALL = "python3 -c 'from app.money import total; total([1])'\n"
SCRIPT = "#!/usr/bin/env python3\nfrom app.money import total\nprint(total([1]))\n"
TOTAL = "def total(items):\n    return sum(items){}\n"
LONG_TEST = "".join(f"def test_{n}():\n    assert total([{n}]) == {n}\n\n\n" for n in range(300))


class OutsideCallers(Repo):
    def test_callers_and_tests_outside_py_files_are_listed(self):
        self.base = self.commit({"bin/report": SCRIPT, "run.sh": CALL, "tests/money.bats": CALL})
        text = self.built({"app/money.py": CHANGE["app/money.py"]})
        self.assertIn("bin/report:", section(text, "Callers"))
        self.assertIn("run.sh:", section(text, "Callers"))
        self.assertIn("tests/money.bats:", section(text, "Tests that name a changed function"))

    def test_a_cmake_file_that_runs_a_changed_script_is_a_caller(self):
        self.base = self.commit({"CMakeLists.txt": "add_custom_target(d COMMAND ./deploy.sh)\n"})
        text = self.built({"deploy.sh": CHANGE["deploy.sh"]})
        self.assertIn("CMakeLists.txt:", section(text, "Callers"))


class ProseCallers(Repo):
    def test_prose_that_names_a_function_leaves_its_caller_in(self):
        guide = "".join(f"The total on line {n} is rounded.\n" for n in range(2000))
        self.base = self.commit({"docs/guide.md": guide})
        text = self.built({"app/money.py": CHANGE["app/money.py"], "docs/guide.md": guide + "One more line.\n"})
        self.assertIn("### app/bill.py:4 bill", section(text, "Callers"))


class SourceFirst(Repo):
    def test_a_long_test_leaves_the_source_diff_and_function_in(self):
        self.base = self.commit({"workshop/money.py": TOTAL.format("")})
        text = self.built({"workshop/money.py": TOTAL.format(" + 1"), "tests/test_money.py": LONG_TEST, "docs/money.md": "A line on money.\n" * 1000, "evals/money.py": LONG_TEST}, cap=12_000)
        self.assertIn("+    return sum(items) + 1", section(text, "The diff"))
        self.assertIn("### workshop/money.py:1 total", section(text, "Changed functions"))

    def test_source_callers_and_callees_come_before_those_in_evals(self):
        user = "def use_{0}(items):\n    return total(items)\n\n\ndef helper():\n    return {0}\n"
        self.base = self.commit({"workshop/money.py": TOTAL.format(""), "evals/use.py": user.format(1), "workshop/use.py": user.format(2)})
        text = self.built({"workshop/money.py": TOTAL.format(" + helper()"), "evals/use.py": user.format(1) + "\n\nSEEN = 1\n"})
        for title, name in (("Callers", "use_"), ("Callees", "helper")):
            said = section(text, title)
            self.assertLess(said.index("### workshop/use.py:"), said.index("### evals/use.py:"), title)

    def test_the_cut_list_names_each_source_file(self):
        body = "".join(f"    x{n} = {n}\n" for n in range(400))
        text = self.built({f"workshop/part{n}.py": f"def part{n}():\n{body}" for n in range(6)}, cap=12_000)
        said = text.partition("\n## Cut by the cap\n")[2]
        for label in ("diff of", "changed functions"):
            line = next(line for line in said.split("\n") if line.startswith(f"- {label}:") and ", in " in line)
            for n in range(1, 6):
                self.assertIn(f"`workshop/part{n}.py`", line, label)


if __name__ == "__main__":
    unittest.main()
