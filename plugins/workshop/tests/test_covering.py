import isolation  # noqa: F401
import os
import random
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from workshop.covering import MOST, _near, commands  # noqa: E402
from workshop.engine import Engine, Stop  # noqa: E402
from workshop.engine_base import FULL_SUITE  # noqa: E402
from workshop.launch import bad_commands  # noqa: E402
from workshop.pipeline import load  # noqa: E402
from workshop.store import Store  # noqa: E402
from workshop.tools import Tools, script  # noqa: E402
from fakes import Case, FakeSource, FakeThrottle, FakeTools  # noqa: E402

TOUCHED = {"tests/*.bats": "bats {files}", "py/test_*.py": "pytest {files}"}
# What the shell acts on, or what ends the quotes, comment or line that a name is written in.
ODD = ["'", '"', "\\", "\n", "\r", "\t", " ", ";", "&", "|", ">hit", "<", "(", ")", "$(touch hit)", "`touch hit`", "\ntouch hit;", "';touch hit;'", "$HOME", "${X}", "*", "?", "[a]", "~", "#", "!", "-", "--", "=", "%s", "{files}", "{a,b}", "é", "是", "a"]
PROMPTS = Path(__file__).resolve().parents[1] / "workshop" / "prompts"


class Files(unittest.TestCase):
    def setUp(self):
        self.work = Path(tempfile.mkdtemp())
        subprocess.run(["git", "init", "-q"], cwd=self.work, check=True)
        self.write(".gitignore", "junk/\n")

    def write(self, path, text=""):
        (self.work / path).parent.mkdir(parents=True, exist_ok=True)
        (self.work / path).write_text(text, encoding="utf-8")

    def picked(self, *changed, touched=TOUCHED):
        return commands(self.work, touched, {pattern: Tools().listed(self.work, pattern) for pattern in touched}, list(changed))

    def test_a_changed_test_file_always_runs_and_a_deleted_one_is_left_out(self):
        self.write("tests/a.bats")
        self.write("py/test_b.py")
        said, *ran = self.picked("tests/a.bats", "tests/gone.bats", "py/fakes.py")
        self.assertEqual(ran, ["bats tests/a.bats", "# No test file to run for py/test_*.py, so its command is skipped."])
        self.assertIn("1 changed test file and 0 of the 0 that cover", said)
        self.assertIn("CI runs all 2.", said)

    def test_a_code_change_runs_the_tests_that_import_it_name_it_or_share_its_name(self):
        self.write("py/test_import.py", "from app import store, tools\n")
        self.write("py/test_tools_more.py")
        self.write("py/test_word.py", "# the tools we use\nself.tools.go()\n")
        self.write("tests/run.bats", 'run "$ROOT/bin/wt-open" x\n')
        self.write("tests/other.bats", "run wt-open-all\n")
        self.assertEqual(self.picked("app/tools.py", "bin/wt-open")[1:], ["bats tests/run.bats", "pytest py/test_tools_more.py py/test_import.py"])

    def test_a_changed_helper_runs_the_tests_that_import_it(self):
        self.write("py/test_a.py", "from fakes import Case\n")
        self.assertEqual(self.picked("py/fakes.py")[2], "pytest py/test_a.py")

    def test_past_the_cap_the_closest_run_and_the_rest_are_named_for_ci(self):
        for number in range(MOST + 5):
            self.write(f"py/test_n{number:02}.py", "import engine\n")
        self.write("py/test_engine.py")
        self.write("py/test_edited.py")
        said, _, ran = self.picked("app/engine.py", "py/test_edited.py")
        self.assertEqual(len(ran.split()) - 1, MOST + 1)  # a changed one is on top of the cap
        self.assertTrue(ran.startswith("pytest py/test_edited.py py/test_engine.py "))
        self.assertIn(f"{MOST} of the {MOST + 6} that cover changed code", said)
        self.assertIn(f"Left to CI: 6, closest first: py/test_n{MOST - 1:02}.py", said)

    def test_the_note_counts_every_file_left_and_names_the_closest_ten(self):
        for number in range(MOST + 25):
            self.write(f"py/test_n{number:02}.py", "import engine\n")
        said = self.picked("app/engine.py")[0]
        self.assertTrue(said.endswith(f"Left to CI: 25, closest first: {', '.join(f'py/test_n{number:02}.py' for number in range(MOST, MOST + 10))}"), said)

    def test_the_same_files_run_in_the_same_order_and_ten_left_are_named_at_most(self):
        def before(found, changed):  # which files ran before the note was cut short
            tests = sorted({path for paths in found.values() for path in paths})
            edited = [path for path in tests if path in changed]
            near = _near(self.work, [path for path in tests if path not in edited], [path for path in changed if path not in tests])
            return [*edited, *near[:MOST]], near[MOST:]

        pool = [f"{folder}/test_{stem}{number:02}.py" for folder in ("py", "py/deep") for stem in ("engine_", "other_") for number in range(30)]
        for path in pool:
            self.write(path)
        for seed in range(100):
            pick = random.Random(seed)
            found = {"py/*.py": sorted(pick.sample(pool, pick.randrange(len(pool))))}
            for path in found["py/*.py"]:
                self.write(path, "import engine\n" * pick.randrange(3))
            changed = ["app/engine.py", *pick.sample(pool, pick.randrange(4))]
            ran, left = before(found, changed)
            said, *got = commands(self.work, {"py/*.py": "run {files}"}, found, changed)
            with self.subTest(seed=seed):
                self.assertEqual([item.split()[1:] for item in got if not item.startswith("#")], [ran] if ran else [])
                self.assertEqual(re.findall(r"py/\S+?\.py", said), left[:10])

    def test_qa_starts_on_a_change_that_2000_test_files_cover(self):
        for number in range(2000):
            self.write(f"py/test_engine_covered_by_many_files_{number:04}.py")
        got = self.picked("app/engine.py", touched={"py/test_*.py": "echo ran {files}"})
        report, finished = self.work / "qa.md", self.work / "qa.exit"
        started, popen = [], subprocess.Popen
        with mock.patch("subprocess.Popen", lambda *args, **options: started.append(popen(*args, **options)) or started[-1]):
            Tools().start_command(["true", *got], self.work, report, finished)
        started[0].wait()
        self.assertEqual(finished.read_text(encoding="utf-8").strip(), "0")
        self.assertIn("\nran py/test_engine_covered_by_many_files_0000.py ", report.read_text(encoding="utf-8"))

    def qa(self, got):
        """Starts these as `qa` does, and gives its exit code and report."""
        report, finished = self.work / "qa.md", self.work / "qa.exit"
        started, popen = [], subprocess.Popen
        with mock.patch("subprocess.Popen", lambda *args, **options: started.append(popen(*args, **options)) or started[-1]):
            Tools().start_command(got, self.work, report, finished)
        started[0].wait()
        return finished.read_text(encoding="utf-8").strip(), report.read_text(encoding="utf-8")

    def test_qa_starts_however_many_test_files_cover_the_change_or_changed(self):
        names = [f"py/test_engine_covered_by_many_files_{number:04}.py" for number in range(3000)]
        for path in names:
            self.write(path, "import engine\n")
        for form, changed in (("covering", ["app/engine.py"]), ("changed", names)):
            with self.subTest(form=form):
                code, report = self.qa(self.picked(*changed, touched={"py/test_*.py": "echo ran {files}"}))
                self.assertEqual(code, "0")
                self.assertIn(f"\nran {names[0]} ", report)
                self.assertIn("Left to CI: ", report)

    def test_changed_files_past_the_room_in_one_command_are_counted_and_left_to_ci(self):
        names = [f"py/test_many_{number:04}_{'x' * 30}.py" for number in range(6000)]
        for path in [*names, "py/test_engine.py"]:
            self.write(path)
        code, report = self.qa(self.picked("app/engine.py", *names, touched={"py/test_*.py": "printf '%s\\n' {files}"}))
        ran = [line for line in report.splitlines() if line.startswith("py/")]
        self.assertEqual((code, ran), ("0", names[: len(ran)]))
        left = 6001 - len(ran)
        self.assertIn(f"{len(ran)} changed test files and 0 of the 1 that cover changed code run here. CI runs all 6001. {left} didn't fit in one command. Left to CI: {left}, closest first: {names[len(ran)]}, ", report)

    def test_the_room_is_shared_by_every_place_that_takes_files(self):
        names = [f"{folder}/test_many_{number:04}_{'x' * 30}.py" for folder in ("more", "py") for number in range(1500)]
        for path in names:
            self.write(path)
        for touched in ({"more/*.py": "true {files}", "py/*.py": "true {files}"}, {"*/test_*.py": "true {files}; true {files}"}):
            with self.subTest(touched=touched):
                code, report = self.qa(self.picked(*names, touched=touched))
                self.assertEqual(code, "0")
                self.assertRegex(report, r"\d+ didn't fit in one command")

    def test_a_name_counts_as_the_bytes_it_takes_in_the_script(self):
        for odd in ("'" * 100, "é" * 100):
            names = [f"py/test_{odd}{number:04}.py" for number in range(800)]
            for path in names:
                self.write(path)
            with self.subTest(odd=odd[0]):
                code, report = self.qa(commands(self.work, {"py/*.py": "true {files}"}, {"py/*.py": names}, names))
                self.assertEqual(code, "0", report[-500:])
                self.assertIn("didn't fit in one command", report)

    def test_no_test_for_the_change_is_said(self):
        self.write("tests/a.bats")
        said, *rest = self.picked("app/lonely.py")
        self.assertIn("0 changed test files and 0 of the 0 that cover changed code", said)
        self.assertTrue(all(one.startswith("# ") for one in rest))

    def test_a_files_name_is_never_run_as_shell(self):
        odd = "py/test_a'b $(touch hit)\ntouch hit;.py"
        self.write(odd, "import engine\n")
        self.write("-x.py")
        got = self.picked(odd, "-x.py", touched={"py/test_*.py": "printf '%s|' {files}", "*.py": "echo {files}"})
        done = subprocess.run(["sh", "-c", script(got)], cwd=self.work, capture_output=True, text=True, check=True)
        self.assertIn(f"{odd}|", done.stdout)
        self.assertIn("\n./-x.py\n", done.stdout)
        self.assertFalse((self.work / "hit").exists())

        for number in range(MOST + 1):
            self.write(f"py/test_{number}\ntouch hit;.py", "import engine\n")
        subprocess.run(["sh", "-c", script(self.picked("app/engine.py", touched={"py/test_*.py": "true {files}"}))], cwd=self.work, capture_output=True, check=True)
        self.assertFalse((self.work / "hit").exists())

    def test_every_generated_name_arrives_whole_and_runs_nothing(self):
        out = Path(tempfile.mkdtemp()) / "names"
        for seed in range(60):
            pick = random.Random(seed)
            self.work = Path(tempfile.mkdtemp())
            tests = [f"{pick.choice(('', 'py/'))}{''.join(pick.choices(ODD, k=pick.randrange(1, 9)))}{number}.py" for number in range(MOST + 15)]
            for path in tests:
                self.write(path, "import engine\n")
            changed = pick.sample(tests, pick.randrange(12))
            code = pick.randrange(2)
            got = commands(self.work, {"*.py": f"printf '%s\\0' {{files}} > \"$OUT\"; exit {code}"}, {"*.py": tests}, ["app/engine.py", *changed])
            done = subprocess.run(["sh", "-c", script(got)], cwd=self.work, env=os.environ | {"OUT": str(out)}, capture_output=True, check=False)
            arrived = os.fsdecode(out.read_bytes()).split("\0")[:-1]
            near = _near(self.work, [path for path in tests if path not in changed], ["app/engine.py"])
            with self.subTest(seed=seed):
                self.assertEqual((done.returncode, done.stderr), (code, b""))
                self.assertEqual(arrived, [f"./{path}" if path.startswith("-") else path for path in [*sorted(changed), *near[:MOST]]])
                self.assertEqual({str(path.relative_to(self.work)) for path in self.work.rglob("*") if path.is_file()}, set(tests))

    def test_only_files_git_knows_or_would_add_are_tests(self):
        self.write("junk/test_a.py")
        self.write("deep/er/test_b.py")
        self.assertEqual(Tools().listed(self.work, "**/test_*.py"), ["deep/er/test_b.py"])


class Config(unittest.TestCase):
    def check(self, touched, qa="lint"):
        return bad_commands({"repos": {"r": {"commands": {"touched": touched} | ({"qa": qa} if qa else {})}}})

    def test_a_bad_setting_is_named_at_startup(self):
        self.assertEqual(self.check(TOUCHED), "")
        for bad in ("bats", ["bats {files}"], {}, {"tests/*.bats": "bats tests/"}, {"tests/*.bats": ["bats {files}"]}, {" ": "bats {files}"}, {"/tests/*": "bats {files}"}):
            self.assertIn("repos.r.commands.touched ", self.check(bad), bad)
        self.assertIn("needs a qa command", self.check(TOUCHED, qa=""))


class Runs(Case):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp())
        self.now = 1000.0
        self.tools, self.source = FakeTools(self.root), FakeSource()
        self.engine = Engine(self.tools, Store(self.root / "state"), lambda run: self.source, FakeThrottle(), clock=lambda: self.now)
        self.commands = {"qa": "lint", "touched": {"tests/*.bats": "bats {files}"}}

    def at(self, step, pipeline=None, **more):
        run = self.engine.start("r", "1", self.root, "main", pipeline or load("delivery"), self.source, commands=self.commands, **more)
        run.step, run.phase = run.index_of(step), ""
        return run

    def test_qa_runs_the_quick_checks_and_the_touched_tests(self):
        run = self.at("qa")
        work = Path(run.worktree)
        (work / "tests").mkdir(parents=True, exist_ok=True)
        (work / "tests" / "a.bats").write_text("", encoding="utf-8")
        self.tools.listed = lambda work, pattern: ["tests/a.bats"]
        self.tools.touched_files = ["tests/a.bats"]
        self.engine.advance(run)
        quick, said, ran = self.tools.commands[-1]
        self.assertEqual((quick, ran), ("lint", "bats tests/a.bats"))
        self.assertIn("1 changed test file", said)
        self.assertEqual(self.tools.touched_between[0], "abc123")

    def test_qa_takes_the_line_for_full_suites_only_where_it_runs_one(self):
        self.tools.listed = lambda work, pattern: []
        for touched in (False, True):
            with self.subTest(touched=touched):
                commands = self.commands if touched else {"qa": "lint"}
                run = self.engine.start("r", "1", self.root, "main", load("delivery"), self.source, commands=commands, restart=touched)
                run.step, run.phase = run.index_of("qa"), ""
                with mock.patch.object(self.tools, "start_command", wraps=self.tools.start_command) as started:
                    run = self.engine.advance(run)
                self.assertEqual((started.call_args.kwargs["full"], started.call_args.kwargs["line"]), (not touched, self.engine.store.files(run) / "qa.line"))
        self.now += 46 * 60
        self.engine.advance(run)
        self.assertEqual(self.tools.stopped, [4242])  # the limit counts from the start

    def test_a_work_item_whose_pipeline_never_watches_ci_is_refused(self):
        with self.assertRaisesRegex(Stop, "no `ci` step after `qa`"):
            self.at("qa", load("gated"))
        self.commands.pop("touched")
        self.at("qa", load("gated"))

    def test_prompts_name_test_files_only_where_the_setting_is_on(self):
        for touched in (True, False):
            if not touched:
                self.commands.pop("touched")
            run = self.engine.advance(self.at("build", **({} if touched else {"restart": True})))
            sent = max(self.engine.store.files(run).glob("prompt-build-*.md"), key=lambda path: path.stat().st_mtime_ns).read_text(encoding="utf-8")
            self.assertEqual("Never run the full test suite" in sent, touched)
            self.assertEqual("workshop suite -- " in sent, not touched)
            self.assertIn("workshop suite --files -- ", sent)

    def test_the_ci_fix_is_told_how_to_read_a_failed_job_while_others_run(self):
        self.assertIn("/actions/jobs/<job>/logs", (PROMPTS / "fix-ci.md").read_text(encoding="utf-8"))

    def test_every_prompt_that_speaks_of_a_full_suite_uses_the_line_that_gets_swapped(self):
        said = [path for path in PROMPTS.glob("*.md") if "workshop suite" in path.read_text(encoding="utf-8")]
        self.assertGreater(len(said), 10)
        for path in said:
            self.assertEqual(path.read_text(encoding="utf-8").count("workshop suite"), path.read_text(encoding="utf-8").count(FULL_SUITE) * FULL_SUITE.count("workshop suite"), path.name)


if __name__ == "__main__":
    unittest.main()
