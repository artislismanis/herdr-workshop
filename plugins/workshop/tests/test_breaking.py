"""The script that breaks each changed line and runs the tests that ran it: features/breaks.md."""

import isolation  # noqa: F401
import os
import random
import re
import signal
import subprocess
import sys
import tempfile
import textwrap
import time
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from workshop import breaking, cores, suite  # noqa: E402
from workshop.breaking import MISSED, NOTICED, UNTRIED, Break  # noqa: E402
from workshop.store import Store  # noqa: E402

COMMANDS = {"tests/test_*.py": f"{sys.executable} -m pytest -q {{files}}"}
CALC = """
def allowed(age, banned):
    if age < 18:
        raise ValueError("too young")
    return age < 120 and not banned
"""
GOOD = """
import pytest
from calc import allowed

def test_refuses_a_child():
    with pytest.raises(ValueError):
        allowed(17, False)

def test_bounds():
    assert allowed(18, False) and allowed(119, False)
    assert not allowed(120, False) and not allowed(30, True)
"""
WEAK = """
from calc import allowed

def test_lets_an_adult_in():
    assert allowed(30, False)
"""


class Grants:
    """Stands in for the pool of cores, with this many free."""

    inside = False

    def __init__(self, size):
        self.size = size

    def take(self):
        return [], []

    def leave(self):
        pass


class Repo(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.repo = self.root / "repo"
        self.repo.mkdir()
        self.git("init", "-q", "-b", "main")
        self.git("config", "user.name", "t")
        self.git("config", "user.email", "t@t")
        self.write("tests/conftest.py", "import os, sys\nsys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))\n")
        self.base = self.commit()

    def git(self, *args):
        return subprocess.run(["git", *args], cwd=self.repo, check=True, capture_output=True, text=True).stdout.strip()

    def write(self, name, text):
        path = self.repo / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(textwrap.dedent(text).lstrip("\n"), encoding="utf-8")

    def commit(self):
        self.git("add", "-A")
        self.git("commit", "-q", "--allow-empty", "-m", "c")
        return self.git("rev-parse", "HEAD")

    def job(self, **more):
        tree = self.git("rev-parse", f"{self.commit()}^{{tree}}")
        return {"repo": str(self.repo), "base": self.base, "tree": tree, "work": str(self.root / "work" / "one"), "clean": str(self.root / "work"), "minutes": 5, "commands": COMMANDS, "out": str(self.root / "out.json")} | more

    def run_breaks(self, **more):
        return breaking.breaks(self.job(**more))

    def outcomes(self, result):
        return {(one.path, one.what): (one.result, one.why) for one in result["breaks"]}

    def found(self, result, text):
        return next(one for one in result["breaks"] if text in one.what)


class Outcomes(Repo):
    def test_a_good_test_notices_each_kind_of_break(self):
        self.write("calc.py", CALC)
        self.write("tests/test_calc.py", GOOD)
        result = self.run_breaks()
        self.assertTrue(result["finished"], result["notes"])
        for kind in ("check taken out: `if age < 18`", "condition loosened: `not banned` dropped", "condition loosened: the limit of `age < 120`", "`allowed` does nothing"):
            self.assertEqual(self.found(result, kind).result, NOTICED, kind)
        self.assertEqual({one.result for one in result["breaks"]}, {NOTICED}, breaking.render(result))

    def test_a_weak_test_leaves_breaks_unnoticed_and_names_the_tests_that_ran(self):
        self.write("calc.py", CALC)
        self.write("tests/test_calc.py", WEAK)
        result = self.run_breaks()
        check = self.found(result, "check taken out: `if age < 18`")
        self.assertEqual((check.result, check.tests), (MISSED, ["tests/test_calc.py::test_lets_an_adult_in"]))
        self.assertIn("`tests/test_calc.py::test_lets_an_adult_in`", breaking.render(result))
        self.assertEqual(self.found(result, "`raise ValueError").why, breaking.NO_TEST)

    def test_a_line_no_test_runs_is_listed_and_costs_no_test_run(self):
        self.write("tests/test_other.py", "def test_other():\n    pass\n")
        self.base = self.commit()
        self.write("lone.py", "def lone(x):\n    y = x\n    return y\n")
        with mock.patch.object(breaking.Runner, "launch", side_effect=AssertionError("no test covers it")) as launch:
            result = self.run_breaks()
        launch.assert_not_called()
        self.assertEqual({(one.result, one.why) for one in result["breaks"]}, {(MISSED, breaking.NO_TEST)})

    def test_a_row_of_a_data_file_is_taken_out(self):
        self.write("load.py", "import tomllib\nfrom pathlib import Path\n\ndef names():\n    return tomllib.loads((Path(__file__).parent / 'names.toml').read_text())\n")
        self.base = self.commit()
        self.write("names.toml", 'kept = "a"\nloose = "b"\n')
        self.write("tests/test_names.py", "from load import names\n\ndef test_kept():\n    assert names()['kept'] == 'a'\n")
        result = self.run_breaks()
        self.assertEqual(self.found(result, 'row taken out: `kept = "a"`').result, NOTICED, result["notes"])
        self.assertEqual(self.found(result, 'row taken out: `loose = "b"`').result, MISSED)

    def test_a_line_that_only_a_child_process_runs_counts(self):
        self.write("child.py", "def stop(x):\n    if x:\n        raise SystemExit(3)\n\nstop(1)\n")
        self.write("tests/test_child.py", "import subprocess, sys\n\ndef test_child():\n    assert subprocess.run([sys.executable, 'child.py']).returncode == 3\n")
        result = self.run_breaks()
        self.assertEqual(self.found(result, "check taken out").result, NOTICED, breaking.render(result))

    def test_tests_that_fail_with_nothing_broken_never_count_as_noticing(self):
        self.write("calc.py", CALC)
        self.write("tests/test_calc.py", "from calc import allowed\n\ndef test_stale():\n    assert allowed(30, False) == 'yes'\n")
        result = self.run_breaks()
        check = self.found(result, "check taken out: `if age < 18`")
        self.assertEqual((check.result, check.why), (UNTRIED, breaking.RED))
        self.assertNotIn(NOTICED, [one.result for one in result["breaks"]])

    def test_a_break_that_hangs_is_stopped_and_counts_as_noticed_in_this_round_and_the_next(self):
        self.write("count.py", "def over(x):\n    return x > 3\n\ndef count():\n    n = 0\n    while not over(n):\n        n += 1\n    return n\n")
        self.write("tests/test_count.py", "from count import count\n\ndef test_count():\n    assert count() == 4\n")
        with mock.patch.object(breaking, "SPARE", 2.0):
            result = self.run_breaks()
        hung = self.found(result, "`over` does nothing")
        self.assertEqual((hung.result, hung.why), (NOTICED, "its tests hung"), breaking.render(result))

        (self.root / "out.json").rename(self.root / "last.json")
        self.write("other.py", "def other():\n    return 1\n")
        tried = []
        trial = breaking.Tests.trial
        with mock.patch.object(breaking.Tests, "trial", lambda tests, change, *rest: tried.append(change.found.what) or trial(tests, change, *rest)):
            later = self.run_breaks(last=str(self.root / "last.json"))
        self.assertEqual(self.found(later, "`over` does nothing").result, NOTICED)
        self.assertNotIn("`over` does nothing", tried)

    def test_a_renamed_file_and_a_space_in_a_path_are_tried_and_a_deleted_one_is_not(self):
        self.write("old name.py", CALC)
        self.write("gone.py", "x = 1\n")
        self.base = self.commit()
        (self.repo / "gone.py").unlink()
        self.git("mv", "old name.py", "new name.py")
        with (self.repo / "new name.py").open("a") as file:
            file.write("\ndef more(x):\n    return x\n")
        self.write("tests/test_more.py", "import importlib\n\ndef test_more():\n    assert importlib.import_module('new name').more(1) == 1\n")
        result = self.run_breaks()
        self.assertEqual({one.path for one in result["breaks"]}, {"new name.py"})
        self.assertEqual(self.found(result, "`more` does nothing").result, NOTICED, breaking.render(result))

    def test_other_code_is_listed_as_not_tried_and_tests_docs_and_prompts_are_left_out(self):
        self.write("run.sh", "#!/bin/sh\necho hi\n")
        self.write("docs/page.toml", "a = 1\n")
        self.write("prompt.md", "Do it.\n")
        self.write("tests/helper.py", "def helper():\n    return 1\n")
        result = self.run_breaks()
        self.assertEqual({(one.path, one.result) for one in result["breaks"]}, {("run.sh", UNTRIED)})

    def test_a_skipped_file_is_never_run_or_named(self):
        self.write("calc.py", CALC)
        self.write("tests/test_calc.py", WEAK)
        self.write("tests/test_hidden_acceptance.py", GOOD)
        copy = self.root / "held" / "tests" / "test_hidden_acceptance.py"
        copy.parent.mkdir(parents=True)
        copy.write_text(GOOD, encoding="utf-8")
        result = self.run_breaks(hidden=str(self.root / "held"))
        self.assertEqual(self.found(result, "check taken out: `if age < 18`").result, MISSED)
        self.assertNotIn("hidden", breaking.render(result) + (self.root / "out.json").read_text())

    def test_the_worktree_is_left_as_it_was_and_nothing_stays_behind(self):
        self.write("calc.py", CALC)
        self.write("tests/test_calc.py", "from pathlib import Path\nfrom calc import allowed\n\ndef test_writes():\n    Path('calc.py').write_text('')\n    Path('litter').write_text('')\n    assert allowed(30, False)\n")
        job = self.job()
        before = {path: path.read_bytes() for path in self.repo.rglob("*") if path.is_file() and ".git" not in path.parts}
        breaking.breaks(job)
        self.assertEqual({path: path.read_bytes() for path in self.repo.rglob("*") if path.is_file() and ".git" not in path.parts}, before)
        self.assertEqual(self.git("status", "--porcelain"), "")
        self.assertFalse(Path(job["work"]).exists())

    def test_a_test_run_gets_no_token_and_a_home_of_its_own(self):
        self.write("peek.py", "def peek():\n    return 1\n")
        self.write("tests/test_peek.py", f"""
            import os
            from peek import peek

            def test_peek():
                assert os.environ['HOME'] != {os.environ['HOME']!r}
                assert not {{'GH_TOKEN', 'GITHUB_TOKEN', 'SOME_API_KEY', 'SSH_AUTH_SOCK', 'HERDR_ENV'}} & set(os.environ)
                assert not os.path.exists(os.environ['DBUS_SESSION_BUS_ADDRESS'].removeprefix('unix:path='))  # the way to the keyring
                assert peek() == 1
            """)
        with mock.patch.dict(os.environ, {"GH_TOKEN": "t", "SOME_API_KEY": "k", "SSH_AUTH_SOCK": "s", "HERDR_ENV": "1", "DBUS_SESSION_BUS_ADDRESS": f"unix:path={self.root}"}):
            result = self.run_breaks()
        self.assertEqual(self.found(result, "`peek` does nothing").result, NOTICED, breaking.render(result))


class Limits(Repo):
    def setUp(self):
        super().setUp()
        self.write("two.py", "def busy():\n    return 1\n\ndef quiet():\n    return 2\n")
        self.write("tests/test_two.py", "from two import busy, quiet\n\ndef test_a():\n    assert busy() == 1\n\ndef test_b():\n    assert busy() == 1\n\ndef test_c():\n    assert quiet() == 2\n")

    def test_the_line_with_the_fewest_tests_goes_first_and_the_limit_cuts_the_rest(self):
        left = breaking.Runner.left

        def one_break_only(runner):
            return -1 if any(one.get("cut") for one in self.tried) else left(runner)

        self.tried = []
        trial = breaking.Tests.trial

        def spy(tests, change, ran, proven, tell):
            def told(one, outcome, why):
                tell(one, outcome, why)
                self.tried.append({"what": one.what, "cut": True})

            return trial(tests, change, ran, proven, told)

        with mock.patch.object(breaking.Runner, "left", one_break_only), mock.patch.object(breaking.Tests, "trial", spy), mock.patch.object(breaking, "Pool", lambda run: Grants(1)):
            result = self.run_breaks()
        self.assertEqual([one["what"] for one in self.tried], ["`quiet` does nothing"])
        busy = self.found(result, "`busy` does nothing")
        self.assertEqual((busy.result, busy.why), (UNTRIED, "the time limit of 5 minutes was reached"))
        self.assertIn("`two.py:1` `busy` does nothing. The time limit", breaking.render(result))

    def test_the_breaks_go_side_by_side_on_the_free_cores(self):
        running, most = [], []
        launch, end = breaking.Runner.launch, breaking.Runner.end

        def launched(runner, one):
            launch(runner, one)
            running.append(one["process"].pid)
            most.append(len(running))

        def ended(runner, one):
            running.remove(one["process"].pid)
            end(runner, one)

        with mock.patch.object(breaking.Runner, "launch", launched), mock.patch.object(breaking.Runner, "end", ended), mock.patch.object(breaking, "Pool", lambda run: Grants(2)):
            self.run_breaks()
        self.assertEqual(max(most), 2)

    def test_a_slow_test_file_is_cut_so_the_others_can_still_be_tried(self):
        self.write("tests/test_slow.py", "import time\nfrom two import busy\n\ndef test_slow():\n    time.sleep(120)\n")
        with mock.patch.object(breaking, "Pool", lambda run: Grants(2)):
            result = self.run_breaks(minutes=0.5)
        self.assertEqual(self.found(result, "`quiet` does nothing").result, NOTICED, breaking.render(result))

    def test_a_cut_test_file_hides_no_line_of_a_file_it_does_not_cover(self):
        self.write("tests/test_slow.py", "import time\nfrom two import busy\n\ndef test_slow():\n    time.sleep(120)\n")
        self.write("lone.py", "def lone(x):\n    return x\n")
        with mock.patch.object(breaking, "Pool", lambda run: Grants(2)):
            result = self.run_breaks(minutes=0.2)
        self.assertEqual({(one.result, one.why) for one in result["breaks"] if one.path == "lone.py"}, {(MISSED, breaking.NO_TEST)}, breaking.render(result))

    def test_the_file_with_the_most_breaks_keeps_its_tests_when_many_test_files_changed(self):
        for name in "abcdef":
            self.write(f"tests/test_{name}.py", "def test_nothing():\n    pass\n")
        self.write("one.py", "def one():\n    return 1\n")
        self.write("tests/test_one.py", "from one import one\n\ndef test_one():\n    assert one() == 1\n")
        self.write("tests/test_one_more.py", "from one import one\n\ndef test_one():\n    assert one() == 1\n")
        self.write("tests/test_two_more.py", "from two import quiet\n\ndef test_quiet():\n    assert quiet() == 2\n")
        with mock.patch.object(breaking, "MOST_FILES", 3):
            result = self.run_breaks()
        self.assertEqual(result["recorded"], ["tests/test_two.py", "tests/test_one.py", "tests/test_two_more.py"])

    def test_a_line_that_two_tests_run_counts_for_both(self):
        self.write("tests/test_two.py", "from two import busy\n\ndef test_a():\n    busy()\n\ndef test_b():\n    busy()\n")
        found = self.found(self.run_breaks(), "`busy` does nothing")
        self.assertEqual((found.result, sorted(found.tests)), (MISSED, ["tests/test_two.py::test_a", "tests/test_two.py::test_b"]))

    def test_broken_code_has_a_time_of_its_own_so_python_compiles_it_again(self):
        times = []
        launch = breaking.Runner.launch

        def launched(runner, one):
            if not one["call"].lines:
                times.append((one["copy"] / "two.py").stat().st_mtime_ns)
            launch(runner, one)

        with mock.patch.object(breaking.Runner, "launch", launched), mock.patch.object(breaking, "Pool", lambda run: Grants(1)):
            self.run_breaks()
        broken = [at for at in times if at < 10**12]
        self.assertEqual((len(broken), len(set(broken))), (2, 2), times)
        self.assertEqual(len(set(times) - set(broken)), 1, times)  # the unbroken file keeps its own

    def test_the_results_are_not_saved_again_for_each_break(self):
        with mock.patch.object(breaking, "SAVE_EVERY", 600.0), mock.patch.object(breaking, "write_whole", side_effect=breaking.write_whole) as write:
            result = self.run_breaks()
        self.assertLess(write.call_count, 2 + len(result["breaks"]))
        self.assertEqual(breaking.load(self.root / "out.json")[0]["breaks"], result["breaks"])

    def test_time_with_no_core_does_not_count(self):
        started = self.root / "started"
        runner = breaking.Runner(self.root, self.root, Grants(1), 60, started, [])
        with mock.patch.object(breaking.time, "monotonic", side_effect=lambda: self.now), mock.patch.object(breaking.time, "time", side_effect=lambda: self.now):
            self.now = 100.0
            runner.resume()
            self.now = 110.0
            runner.pause()
            self.assertFalse(started.exists())  # so workshop doesn't take it for stuck
            self.now = 500.0
            self.assertEqual(runner.left(), 50)
            runner.resume()
            self.assertEqual((runner.left(), float(started.read_text())), (50, 490))

    def test_time_before_the_first_core_does_not_count(self):
        runner = breaking.Runner(self.root, self.root, Grants(1), 60, None, [])
        with mock.patch.object(breaking.time, "monotonic", return_value=1e9):
            self.assertEqual(runner.left(), 60)

    def test_a_waiting_qa_gets_its_core_first(self):
        pool = breaking.Pool("repo/DE-1")
        self.addCleanup(pool.leave)
        qa = cores.Want(pool.path, Store(self.root / "state", make=False), "repo/DE-2", None, False, False, 1, pool.size)
        with qa:
            self.assertIsNone(pool.take())
            self.assertTrue(qa.take())
            self.addCleanup(lambda: [lock.close() for lock in qa.locks])
        if pool.size > 1 and len(os.sched_getaffinity(0)) > 1:
            locks, given = pool.take()
            self.assertEqual(len(given), 1)
            self.assertNotEqual(given, qa.given)
            for lock in locks:
                lock.close()

    def test_the_pool_is_the_one_of_workshop_suite(self):
        self.assertEqual(breaking.Pool("").path, suite.line_root() / cores.POOL)


class Rounds(Repo):
    def setUp(self):
        super().setUp()
        self.write("calc.py", CALC)
        self.write("tests/test_calc.py", WEAK)
        self.first = self.run_breaks()
        (self.root / "out.json").rename(self.root / "last.json")

    def later(self, **more):
        return self.run_breaks(last=str(self.root / "last.json"), **more)

    def test_the_same_tree_runs_nothing_again(self):
        with mock.patch.object(breaking.Runner, "launch", side_effect=AssertionError("ran")):
            again = self.later()
        self.assertEqual(breaking.render(again), breaking.render(self.first))

    def test_a_new_test_retries_the_unnoticed_breaks_and_no_noticed_one(self):
        noticed = {one.what for one in self.first["breaks"] if one.result == NOTICED}
        self.assertIn("`allowed` does nothing", noticed)
        self.write("tests/test_more.py", GOOD)
        tried = []
        trial = breaking.Tests.trial
        with mock.patch.object(breaking.Tests, "trial", lambda tests, change, *rest: tried.append(change.found.what) or trial(tests, change, *rest)):
            result = self.later()
        self.assertTrue(tried)
        self.assertFalse(noticed & set(tried))
        self.assertEqual({one.result for one in result["breaks"]}, {NOTICED}, breaking.render(result))

    def test_a_changed_line_is_tried_again(self):
        self.write("calc.py", CALC.replace("not banned", "not banned and age"))
        tried = []
        trial = breaking.Tests.trial
        with mock.patch.object(breaking.Tests, "trial", lambda tests, change, *rest: tried.append(change.found.what) or trial(tests, change, *rest)):
            self.later()
        self.assertIn("`allowed` does nothing", tried)

    def test_an_untried_break_never_takes_the_result_of_one_with_the_same_text(self):
        one = "def {0}(x):\n    if x < 0:\n        return 0\n    return x\n"
        self.write("twins.py", one.format("second") + one.format("third"))
        first = self.job()
        found, _ = breaking.changes(self.repo, breaking.changed(self.repo, self.base, first["tree"]), COMMANDS)
        kept = [change.found for change in found if change.found.path == "twins.py"]
        for change in kept:
            change.result = NOTICED if change.line > 4 else UNTRIED  # killed between the two
        self.write("twins.py", one.format("first") + one.format("second") + one.format("third"))
        tree = self.job()["tree"]
        found, _ = breaking.changes(self.repo, breaking.changed(self.repo, self.base, tree), COMMANDS)
        breaking._carry(self.repo, tree, {"tree": first["tree"], "breaks": kept}, found, [])
        carried = {(change.found.line, change.found.what) for change in found if change.found.result == NOTICED}
        self.assertEqual(carried, {(9, "`third` does nothing")})

    def test_saved_results_that_cannot_be_read_try_everything_afresh_and_say_why(self):
        for text in ("{", '{"version": 0}', '{"version": 1, "breaks": [{"other": 1}]}'):
            (self.root / "last.json").write_text(text, encoding="utf-8")
            result = self.later()
            self.assertIn("Every changed line is tried afresh", result["notes"][0], text)
            self.assertIn(NOTICED, [one.result for one in result["breaks"]])


class Failing(Repo):
    def test_a_repo_with_no_test_file_says_that_nothing_was_tried(self):
        (self.repo / "tests" / "conftest.py").unlink()
        self.base = self.commit()
        self.write("calc.py", CALC)
        result = self.run_breaks()
        self.assertEqual({one.result for one in result["breaks"]}, {UNTRIED})
        self.assertIn("Nothing was tried.", breaking.render(result))

    def test_a_failure_of_the_script_says_that_nothing_was_tried(self):
        self.write("calc.py", CALC)
        with mock.patch.object(breaking, "export", side_effect=OSError("disk full")):
            result = self.run_breaks()
        report = breaking.render(result)
        self.assertIn("The script failed: OSError: disk full.", report)
        self.assertIn("Nothing was tried.", report)
        self.assertEqual(breaking.load(self.root / "out.json")[0]["notes"], result["notes"])

    def test_no_test_result_says_that_nothing_was_tried(self):
        self.write("calc.py", CALC)
        self.write("tests/test_calc.py", GOOD)
        result = self.run_breaks(commands={"tests/test_*.py": "false {files}"})
        self.assertIn("couldn't tell which tests run a line", breaking.render(result))
        self.assertEqual({one.result for one in result["breaks"]}, {UNTRIED})

    def test_a_stopped_script_takes_its_test_runs_and_copies_with_it(self):
        self.write("slow.py", "def slow():\n    return 1\n")
        mark = self.root / "started"
        self.write("tests/test_slow.py", f"import time\nfrom pathlib import Path\nfrom slow import slow\n\ndef test_slow():\n    Path({str(mark)!r}).write_text('1')\n    time.sleep(120)\n")
        (self.root / "job.json").write_text(__import__("json").dumps(self.job()), encoding="utf-8")
        script = subprocess.Popen([sys.executable, "-c", "import sys; from workshop import breaking; sys.exit(breaking.main(sys.argv[1:]))", "--job", str(self.root / "job.json")], cwd=Path(__file__).resolve().parents[1], stdout=subprocess.DEVNULL)
        self.addCleanup(script.kill)
        deadline = time.monotonic() + 60
        while not mark.exists() and time.monotonic() < deadline:
            time.sleep(0.05)
        script.send_signal(signal.SIGTERM)
        script.wait(30)
        self.assertEqual(self.marked(), [])
        self.assertFalse((self.root / "work" / "one").exists())
        self.assertEqual({one.result for one in breaking.load(self.root / "out.json")[0]["breaks"]}, {UNTRIED})

    def test_a_script_stopped_between_two_breaks_never_says_that_the_limit_was_reached(self):
        self.write("calc.py", CALC)
        self.write("tests/test_calc.py", GOOD)
        launch = breaking.Runner.launch

        def killed(runner, one):
            if not one["call"].lines:
                raise SystemExit(143)
            launch(runner, one)

        with mock.patch.object(breaking.Runner, "launch", killed), self.assertRaises(SystemExit):
            self.run_breaks()
        self.assertEqual({(one.result, one.why) for one in breaking.load(self.root / "out.json")[0]["breaks"]}, {(UNTRIED, breaking.STOPPED)})

    def marked(self):
        wanted = f"{breaking.MARK}={self.root}/".encode()
        found = []
        for one in Path("/proc").glob("[0-9]*"):
            try:
                found += [one.name for entry in (one / "environ").read_bytes().split(b"\0") if entry.startswith(wanted) and (one / "cmdline").read_bytes()]
            except OSError:
                continue
        return found

    def test_the_next_start_clears_what_a_killed_script_left(self):
        left = self.root / "work" / "old"
        left.mkdir(parents=True)
        child = subprocess.Popen(["sleep", "300"], env={**os.environ, breaking.MARK: f"{left}/c1"}, start_new_session=True)
        self.addCleanup(child.kill)
        breaking.clean(self.root / "work")
        self.assertEqual(child.wait(10), -signal.SIGKILL)
        self.assertFalse(left.exists())

    def test_the_next_start_clears_both_folders_of_a_script_killed_as_it_cleaned_up(self):
        self.write("lone.py", "def lone():\n    return 1\n")
        job, removed = self.job(), []

        def killed(path, **how):
            if removed:
                raise KeyboardInterrupt
            removed.append(path)
            remove(path, **how)

        remove = breaking.shutil.rmtree
        with mock.patch.object(breaking.shutil, "rmtree", killed), self.assertRaises(KeyboardInterrupt):
            breaking.breaks(job | {"clean": ""})
        result = breaking.breaks(job)
        self.assertTrue(result["finished"], result["notes"])
        self.assertFalse(Path(job["work"]).exists() or breaking._temp(Path(job["work"])).exists())


def made(random_):
    """Results with made-up breaks, each with its own place."""
    words = ["a", "b c", "`x`", "é", "line\nbreak", '"q"', "\\", "", "|"]
    text = lambda: " ".join(random_.choice(words) for _ in range(random_.randint(0, 4)))
    breaks = [Break(f"f{random_.randint(0, 3)} {n}.py", random_.randint(1, 999), f"break {n} {text()}", f"k{n}", random_.choice([NOTICED, MISSED, UNTRIED]), text(), [f"t.py::{text()}" for _ in range(random_.randint(0, 8))]) for n in range(random_.randint(0, 30))]
    return {"base": text(), "tree": text(), "finished": random_.random() < 0.5, "minutes": random_.random() * 20, "recorded": [text()], "notes": [text()], "breaks": breaks}


class Properties(unittest.TestCase):
    def test_each_break_is_in_the_report_once_under_its_outcome(self):
        random_ = random.Random(1470)
        for _ in range(300):
            result = made(random_)
            report = breaking.render(result)
            sections = dict(zip(*[iter(re.split(r"^## (.*)$", report, flags=re.MULTILINE)[1:])] * 2))
            for one in result["breaks"]:
                start = f"- `{one.path}:{one.line}` {' '.join(one.what.split())}."
                self.assertEqual(sum(line.startswith(start) for line in report.splitlines()), 1, report)
                self.assertIn(start, sections[{NOTICED: "Noticed", MISSED: "Not noticed", UNTRIED: "Not tried"}[one.result]])

    def test_saved_results_read_back_the_same(self):
        random_ = random.Random(1470)
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "saved.json"
            for _ in range(300):
                result = made(random_)
                path.write_text(breaking.saved(**result), encoding="utf-8")
                self.assertEqual(breaking.load(path), ({"version": breaking.VERSION} | result, ""))

    def test_saved_results_of_a_finished_tree_run_nothing_and_stay_the_same(self):
        random_ = random.Random(1470)
        with tempfile.TemporaryDirectory() as folder:
            last, out = Path(folder) / "last.json", Path(folder) / "out.json"
            for _ in range(100):
                result = made(random_) | {"finished": True}
                last.write_text(breaking.saved(**result), encoding="utf-8")
                job = {"repo": folder, "base": result["base"], "tree": result["tree"], "work": f"{folder}/work", "last": str(last), "out": str(out), "minutes": 1}
                with mock.patch.object(breaking, "changed", side_effect=AssertionError("looked")):
                    again = breaking.breaks(job)
                self.assertEqual(breaking.render(again), breaking.render(result))
                self.assertEqual(out.read_text(encoding="utf-8"), last.read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
