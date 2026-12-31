"""The pack and the plan check ask git for many files or names at once."""

import isolation  # noqa: F401
import os
import subprocess
import unittest
from unittest import mock

from test_pack import Repo, pack, section
from workshop.features import plan_check
from workshop.tools import Tools

TITLES = ("Changed functions", "Callers", "Callees", "Tests that name a changed function")


class Batched(Repo):
    def searches(self, ran, flag):
        return [call.args[0] for call in ran.call_args_list if call.args[0][:2] == ["git", "grep"] and flag in call.args[0]]

    def branch(self, change):
        """The base as `origin/main`, then `change` committed on it."""
        self.git("update-ref", "refs/remotes/origin/main", "HEAD")
        self.commit(change)

    def test_thousands_of_changed_names_are_searched_in_several_patterns(self):
        names = [f"changed_function_number_{n}" for n in range(2500)]
        helpers = [f"called_helper_number_{n}" for n in range(2500)]
        self.base = self.commit({
            "app/many.py": "".join(f"def {name}():\n    pass\n" for name in names),
            "app/helpers.py": f"def {helpers[-1]}():\n    return 1\n",
            "use/last.py": f"def use():\n    {names[-1]}()\n",
            "tests/test_last.py": f"def test_last():\n    {names[-1]}()\n",
        })
        (self.work / "app/many.py").unlink()
        with mock.patch.object(pack, "SECONDS", 300), mock.patch.object(pack.subprocess, "run", wraps=subprocess.run) as ran:
            text = self.built({"app/go.py": "def go():\n" + "".join(f"    {name}()\n" for name in helpers)})
        self.assertEqual(0, len(self.searches(ran, "-F")), "searches with one `-e` for each name")
        for flag in ("-P", "-E"):
            found = self.searches(ran, flag)
            self.assertGreater(len(found), 1, flag)
            self.assertLess(max(len(args[args.index("-e") + 1]) for args in found), 17_000)
        self.assertIn("### use/last.py:1 use", section(text, "Callers"))
        self.assertIn(f"### app/helpers.py:1 {helpers[-1]}", section(text, "Callees"))
        self.assertIn("### tests/test_last.py:1 test_last", section(text, "Tests that name a changed function"))

    def test_a_line_with_names_from_two_patterns_is_listed_once(self):
        with mock.patch.object(pack, "PATTERN", 1):
            text = self.built({"deploy.sh": "#!/bin/sh\nstamp() {\n  date -u\n}\nship() {\n  echo shipped\n}\n", "release.sh": "#!/bin/sh\n. ./deploy.sh\nstamp; ship\n"})
        self.assertEqual(1, section(text, "Callers").count("- release.sh:3:"))

    def test_time_out_between_two_patterns_names_the_parts_not_built(self):
        self.write({"app/money.py": "def round_up(value):\n    return value\n\n\ndef total(items):\n    return 0\n"})
        after, clock, real = Tools().snapshot(self.work), [0.0], pack.Tree.grep

        def run_out(tree, *args, **options):
            found = real(tree, *args, **options)
            clock[0] = pack.SECONDS + 1
            return found

        with mock.patch.object(pack, "PATTERN", 1), mock.patch.object(pack.time, "monotonic", lambda: clock[0]), mock.patch.object(pack.Tree, "grep", run_out), self.assertRaises(pack.Partial) as raised:
            pack.build(self.work, self.base, after)
        self.assertIn("missing or incomplete: Callers, Callees, Tests that name a changed function.\n", raised.exception.text)

    def test_more_changed_files_ask_git_no_more_often(self):
        counts = {}
        for many in (2, 20):
            files = {f"f{n}.py": f"def f{n}():\n    return 1\n" for n in range(many)} | {f"s{n}.sh": f"s{n}() {{\n  date\n}}\n" for n in range(many)}
            self.base = self.commit(files)
            self.branch({path: text.replace("return 1", "return 2").replace("date", "date -u") for path, text in files.items()})
            with mock.patch.object(pack.subprocess, "run", wraps=subprocess.run) as ran:
                pack.build(self.work, self.base, "HEAD")
            diffs = sum(call.args[0][:2] == ["git", "diff"] for call in ran.call_args_list)
            with mock.patch.object(pack.subprocess, "run", wraps=subprocess.run) as ran:
                self.assertEqual(2 * many, len(plan_check.changed(self.work, "main")))
            counts[many] = diffs, ran.call_count
        self.assertEqual(counts[2], counts[20])

    def test_a_path_that_git_quotes_still_gives_its_functions_and_parts(self):
        paths = {"a space.py": "spaced", 'a"quote.py': "quoted", "é.py": "accented"}
        self.base = self.commit({path: f"def {name}():\n    return 1\n" for path, name in paths.items()})
        self.branch({path: f"def {name}():\n    return 2\n" for path, name in paths.items()})
        changed = section(pack.build(self.work, self.base, "HEAD"), "Changed functions")
        for path, name in paths.items():
            self.assertIn(f"### {path}:1 {name}", changed)
        self.assertEqual(sorted(f"{path}#{name}" for path, name in paths.items()), plan_check.changed(self.work, "main"))

    def test_a_renamed_file_gives_only_the_functions_its_edits_touch(self):
        code = "def kept():\n    return 1\n\n\ndef edited():\n    return 2\n\n\ndef also_kept():\n    return 3\n"
        self.base = self.commit({"was.py": code})
        (self.work / "was.py").unlink()
        changed = section(self.built({"now.py": code.replace("return 2", "return 4")}), "Changed functions")
        self.assertIn("### now.py:5 edited", changed)
        self.assertNotIn("kept", changed)

    def test_a_file_with_no_hunk_never_shifts_the_hunks_of_the_next_one(self):
        code = "def one():\n    return 1\n\n\ndef two():\n    return 2\n"
        self.base = self.commit({"a_mode.py": code, "b_binary.py": "\0one", "c_empty.py": "", "d.py": code})
        os.chmod(self.work / "a_mode.py", 0o755)
        os.chmod(self.work / "c_empty.py", 0o755)
        changed = section(self.built({"b_binary.py": "\0two", "d.py": code.replace("return 2", "return 3")}), "Changed functions")
        self.assertIn("### d.py:5 two", changed)
        self.assertEqual(1, changed.count("### "))


if __name__ == "__main__":
    unittest.main()
