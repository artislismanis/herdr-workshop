"""The engine's side of the script that breaks each changed line: features/breaks.md."""

import isolation  # noqa: F401
import json
import random
import shlex
import signal
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from workshop import breaking  # noqa: E402
from workshop.features import breaks  # noqa: E402
from fakes import Case, to_draft  # noqa: E402

COMMANDS = {"qa": "make check", "touched": {"tests/test_*.py": "pytest {files}"}}


class Breaks(Case):
    def setUp(self):
        super().setUp()
        self.tools.tree = "tree1"
        self.tools.listed = lambda work, pattern: []  # no test file, so `touched` adds nothing to qa
        self.set_limit(break_minutes=15)

    def set_limit(self, **repo):
        limit = mock.patch.object(breaks, "config", lambda: {"repos": {"repo": repo}})
        limit.start()
        self.addCleanup(limit.stop)

    def to_review(self, cell="M-high", pipeline=None, **commands):
        """Runs as far as qa, which is then under way."""
        run = self.engine.start("repo", "DE-1", self.root, "main", pipeline or to_draft("ci"), self.source, commands=COMMANDS | commands, cell=cell)
        for _ in range(4):
            if run.current["id"] == "qa":
                break
            done = run.current["id"]
            run = self.finish_agent(run, run.step_agent or run.agent, done, "VERDICT: READY\n" if done == "tasks" else "done")
        self.assertEqual((run.current["id"], run.phase), ("qa", "prompted"))
        return run

    def scripts(self):
        return [command for command in self.tools.commands if "workshop.breaking" in str(command)]

    def qa(self, run, code=0):
        self.engine.store.record(run, "qa.exit").write_text(f"{code}\n")
        return self.engine.advance(run)

    def script_done(self, run, *missed, noticed=("n1",)):
        """The script saves its results and ends."""
        records = self.records()
        job = json.loads((records / "breaks-job.json").read_text(encoding="utf-8"))
        found = [breaking.Break("calc.py", n, f"break {key}", key, outcome, "", ["tests/test_calc.py::test_one"]) for n, (key, outcome) in enumerate([*((key, breaking.MISSED) for key in missed), *((key, breaking.NOTICED) for key in noticed)], 1)]
        (records / "breaks-next.json").write_text(breaking.saved(found, base=job["base"], tree=job["tree"], finished=True), encoding="utf-8")
        (records / "breaks.exit").write_text("0\n")
        return self.engine.advance(run)

    def prompts(self, step):
        return [path.read_text(encoding="utf-8") for path in sorted(self.kept().glob(f"prompt-{step}-*.md"), key=lambda path: int(path.stem.rpartition("-")[2]))]

    def report(self):
        return (self.kept() / "breaks.md").read_text(encoding="utf-8")


class Starting(Breaks):
    def test_it_starts_as_qa_starts_and_a_second_look_starts_nothing(self):
        run = self.to_review()
        self.assertEqual(len(self.scripts()), 1)
        self.assertIn("make check", str(self.tools.commands[-2]))
        self.assertEqual(run.command_pid, 4242)  # qa is still the step's command
        self.engine.advance(run)
        self.assertEqual(len(self.scripts()), 1)

    def test_the_job_names_the_tree_the_base_and_no_hidden_test(self):
        hidden = self.kept() / "hidden-tests" / "tree" / "tests" / "test_secret.py"
        hidden.parent.mkdir(parents=True)
        hidden.write_text("x", encoding="utf-8")
        self.to_review()
        written = (self.records() / "breaks-job.json").read_text(encoding="utf-8")
        job = json.loads(written)
        self.assertEqual((job["tree"], job["base"], job["minutes"], job["commands"]), ("tree1", "abc123", 15, COMMANDS["touched"]))
        self.assertEqual(job["hidden"], str(self.kept() / "hidden-tests" / "tree"))
        self.assertNotIn("test_secret", written)

    def test_the_command_it_starts_runs_the_script(self):
        self.to_review()
        with tempfile.TemporaryDirectory() as folder:
            repo = Path(folder) / "repo"
            repo.mkdir()
            git = lambda *args: subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", *args], cwd=repo, check=True, capture_output=True, text=True).stdout.strip()
            git("init", "-q")
            git("commit", "-q", "--allow-empty", "-m", "base")
            job = {"repo": str(repo), "base": git("rev-parse", "HEAD"), "tree": git("rev-parse", "HEAD^{tree}"), "work": f"{folder}/work", "out": f"{folder}/out.json", "minutes": 1}
            (self.records() / "breaks-job.json").write_text(json.dumps(job), encoding="utf-8")
            done = subprocess.run(shlex.split(self.scripts()[0]), cwd=folder, capture_output=True, text=True, timeout=60)
            self.assertEqual(done.returncode, 0, done.stderr)
            self.assertTrue(breaking.load(Path(folder) / "out.json")[0]["finished"])

    def test_a_second_start_on_the_same_files_starts_nothing(self):
        run = self.to_review()
        random_, last = random.Random(1470), "tree1"
        for _ in range(200):
            tree = f"tree{random_.randint(1, 4)}"
            if random_.random() < 0.3:
                self.script_done(run)
                run.breaks["state"] = "done"
            before, report = len(self.scripts()), run.breaks.get("tree")
            breaks.start(self.engine, run, tree)
            breaks.start(self.engine, run, tree)
            self.assertEqual(len(self.scripts()) - before, int(tree != last), (tree, last, report))
            last = tree

    def test_a_run_at_medium_risk_starts_no_script(self):
        run = self.to_review("M-medium")
        run = self.qa(run)
        self.assertEqual(self.scripts(), [])
        self.assertTrue(self.prompts("ai-review"))
        self.assertNotIn("Which tests notice", self.prompts("ai-review")[0])

    def off(self):
        """No script, no wait and no word of it to the review."""
        self.qa(self.to_review())
        self.assertEqual(self.scripts(), [])
        self.assertEqual(len(self.prompts("ai-review")), 1)
        self.assertNotIn("Which tests notice", self.prompts("ai-review")[0])

    def test_zero_minutes_turns_it_off(self):
        self.set_limit(break_minutes=0)
        self.off()

    def test_it_is_off_in_a_repo_that_sets_no_limit(self):
        self.set_limit()
        self.off()

    def test_it_is_off_with_no_config_at_all(self):
        with mock.patch.object(breaks, "config", side_effect=FileNotFoundError):
            self.off()

    def test_a_time_limit_that_is_no_whole_number_is_refused(self):
        for value in (-1, 1.5, "15", True):
            self.assertIn("repos.repo.break_minutes", breaks.check_config({"repos": {"repo": {"break_minutes": value}}}), value)
        for value in (0, 15):
            self.assertEqual(breaks.check_config({"repos": {"repo": {"break_minutes": value}}}), "")


class Waiting(Breaks):
    def test_the_first_review_waits_for_the_script(self):
        run = self.qa(self.to_review())
        self.assertEqual((run.current["id"], run.phase, run.stands), ("ai-review", "", "working"))
        run = self.engine.advance(run)
        self.assertEqual(self.prompts("ai-review"), [])
        run = self.script_done(run)
        self.assertEqual(run.phase, "prompted")
        self.assertIn(f"Read `{self.kept() / 'breaks.md'}`", self.prompts("ai-review")[0])
        self.assertIn("`calc.py:1` break n1.", self.report())

    def test_waiting_for_a_core_counts_for_nothing_and_past_the_limit_it_is_stopped(self):
        run = self.qa(self.to_review())
        self.now += 2 * 3600
        run = self.engine.advance(run)
        self.assertEqual((self.prompts("ai-review"), self.tools.stopped), ([], []))
        (self.records() / "breaks.started").write_text(str(self.now), encoding="utf-8")
        self.now += 15 * 60
        run = self.engine.advance(run)
        self.assertEqual(self.prompts("ai-review"), [])
        self.now += breaks.GRACE + 1
        self.engine.advance(run)
        self.assertEqual(self.tools.stopped, [4242])
        self.assertTrue(self.prompts("ai-review"))
        self.assertIn("Nothing was tried.", self.report())

    def test_a_script_that_died_holds_no_run_and_the_log_says_why(self):
        run = self.to_review()
        self.tools.dead = {4242}
        (self.records() / "breaks-next.json").write_text("{", encoding="utf-8")
        self.qa(run)
        self.assertTrue(self.prompts("ai-review"))
        event = [one for one in self.engine.store.history() if one["type"] == "breaks"][-1]
        self.assertIn("The script saved no result. breaks-next.json can't be read", event["reason"])

    def test_a_script_killed_halfway_starts_again_with_the_next_qa_on_the_same_files(self):
        run = self.qa(self.to_review())
        cut = [breaking.Break("calc.py", 1, "break k1", "k1", breaking.MISSED), breaking.Break("calc.py", 2, "break k2", "k2")]
        (self.records() / "breaks-next.json").write_text(breaking.saved(cut, tree="tree1"), encoding="utf-8")
        self.tools.dead = {4242}
        run = self.engine.advance(run)
        self.assertEqual((run.current["id"], len(self.scripts())), ("build", 1))
        self.assertIn("break k2. The script stopped before it.", self.report())
        self.tools.dead = set()  # qa has the same number here
        run = self.finish_agent(run, run.step_agent, "build")
        self.assertEqual((run.current["id"], len(self.scripts())), ("qa", 2))
        last = json.loads((self.records() / "breaks-job.json").read_text(encoding="utf-8"))["last"]
        self.assertEqual(breaking.load(Path(last))[0]["breaks"], cut)  # so it tries k2, and keeps what was noticed
        run = self.qa(run)
        self.tools.dead = {4242}  # killed again, and the review goes on without it
        self.engine.advance(run)
        self.assertEqual(len(self.scripts()), 2)
        self.assertTrue(self.prompts("ai-review"))

    def test_a_script_killed_before_any_review_looked_starts_again_with_the_next_qa_on_the_same_files(self):
        run = self.to_review()
        saved = [breaking.Break("calc.py", 1, "break k1", "k1", breaking.NOTICED), breaking.Break("calc.py", 2, "break k2", "k2")]
        (self.records() / "breaks-next.json").write_text(breaking.saved(saved, tree="tree1"), encoding="utf-8")
        breaks.start(self.engine, run, "tree1", again=True)
        self.assertEqual(len(self.scripts()), 1)  # it's still at work
        self.tools.dead = {4242}
        breaks.start(self.engine, run, "tree1", again=True)
        self.assertEqual((len(self.scripts()), run.breaks["state"]), (2, "running"))
        self.assertEqual(breaking.load(self.records() / "breaks.json")[0]["breaks"], saved)  # so it tries k2 alone

    def test_the_next_start_ends_a_script_that_outlived_its_shell(self):
        self.to_review()
        ready = "import sys, time; print('ready', flush=True); time.sleep(300)"
        words = shlex.split(self.scripts()[0])
        script = subprocess.Popen([*words[: words.index("-c") + 1], ready], stdout=subprocess.PIPE)
        self.addCleanup(script.stdout.close)
        self.addCleanup(script.kill)
        self.assertEqual(script.stdout.readline(), b"ready\n")
        breaking.clean(Path(json.loads((self.records() / "breaks-job.json").read_text(encoding="utf-8"))["clean"]))
        self.assertEqual(script.wait(10), -signal.SIGKILL)

    def test_results_of_another_tree_never_count(self):
        run = self.qa(self.to_review())
        (self.records() / "breaks-next.json").write_text(breaking.saved([breaking.Break("calc.py", 1, "old", "k", breaking.MISSED)], tree="other"), encoding="utf-8")
        (self.records() / "breaks.exit").write_text("0\n")
        self.engine.advance(run)
        self.assertNotIn("old", self.report())
        self.assertEqual(self.prompts("build")[1:], [])

    def test_a_script_that_cannot_start_holds_no_run(self):
        def start(command, *args, **kwargs):
            if "workshop.breaking" in str(command):
                raise OSError("no memory")
            return type(self.tools).start_command(self.tools, command, *args, **kwargs)

        with mock.patch.object(self.tools, "start_command", start):
            self.qa(self.to_review())
        self.assertIn("The script didn't start: no memory.", self.report())
        self.assertTrue(self.prompts("ai-review"))

    def test_a_qa_that_fails_stops_the_script_and_the_next_qa_starts_a_new_one(self):
        run = self.to_review()
        run = self.qa(run, 1)
        self.assertEqual(self.tools.stopped, [4242])
        self.tools.tree = "tree2"
        run = self.finish_agent(run, run.step_agent, "build")
        self.assertEqual(run.current["id"], "qa")
        self.assertEqual(len(self.scripts()), 2)
        self.assertEqual(json.loads((self.records() / "breaks-job.json").read_text())["tree"], "tree2")

    def saved_so_far(self):
        """The script on `tree1` has saved one result and is still at work."""
        found = [breaking.Break("calc.py", 1, "break k1", "k1", breaking.NOTICED), breaking.Break("calc.py", 2, "break k2", "k2")]
        (self.records() / "breaks-next.json").write_text(breaking.saved(found, tree="tree1"), encoding="utf-8")
        return found

    def test_a_script_still_at_work_as_the_files_change_is_stopped_and_what_it_found_is_kept(self):
        run, found = self.to_review(), self.saved_so_far()
        breaks.start(self.engine, run, "tree2", again=True)
        self.assertEqual((self.tools.stopped, len(self.scripts())), ([4242], 2))
        self.assertEqual(breaking.load(self.records() / "breaks.json")[0]["breaks"], found)

    def test_what_it_found_on_files_that_failed_qa_is_dropped(self):
        run = self.to_review()
        self.saved_so_far()
        run = self.qa(run, 1)
        self.tools.tree = "tree2"
        self.finish_agent(run, run.step_agent, "build")
        self.assertEqual(len(self.scripts()), 2)
        self.assertFalse((self.records() / "breaks.json").exists())


class FindingTest(Breaks):
    writes_notes = True

    def test_one_that_fails_in_qa_stops_the_script(self):
        self.tools.read_file = lambda path: path.read_text() if path.is_file() else None
        run = self.script_done(self.qa(self.to_review(pipeline=to_draft(), test="pytest", touched={})))
        for folder in (self.kept() / "finding-tests" / "F1", self.tools.work):
            (folder / "tests").mkdir(parents=True, exist_ok=True)
            (folder / "tests" / "test_f1.py").write_text("def test_lines(): assert kept()\n")
        run = self.finish_agent(run, run.step_agent, "ai-review", "## Findings\n\n### F1 blocking: Lines are lost\n\nIn a.py:3.\n\nTest: tests/test_f1.py::test_lines\nFiles: tests/test_f1.py\n\nVERDICT: CHANGES_NEEDED\n")
        self.tools.tree = "tree2"
        run = self.qa(self.finish_agent(run, run.step_agent, "build"))
        self.assertEqual((run.phase, len(self.scripts()), self.tools.stopped), ("proof-red-F1", 2, []))
        for _ in ("red", "green"):
            (self.records() / f"{run.phase}.exit").write_text("1\n")
            run = self.engine.advance(run)
        self.assertEqual((run.current["id"], self.tools.stopped, run.breaks["state"]), ("build", [4242], "stopped"))


class SecondRead(Breaks):
    def test_security_reads_the_report_ai_review_read_and_starts_no_script(self):
        run = self.script_done(self.qa(self.to_review()))
        run.reads = {"ai-review": ["tree1", "PASS"]}
        self.tools.tree = "tree2"  # a review left a file behind
        self.assertFalse(breaks.holds(self.engine, run, {"id": "security", "kind": "agent"}))
        self.assertEqual(len(self.scripts()), 1)


class SendingBack(Breaks):
    def again(self, run, tree, *missed):
        """The builder's fix, then qa and the script on the files it left."""
        self.tools.tree = tree
        run = self.finish_agent(run, run.step_agent, "build")
        return self.script_done(self.qa(run), *missed)

    def test_an_unnoticed_break_goes_to_build_before_the_review_starts(self):
        run = self.script_done(self.qa(self.to_review()), "k1")
        self.assertEqual(run.current["id"], "build")
        self.assertEqual(self.prompts("ai-review"), [])
        self.assertIn(f"Read `## Not noticed` in `{self.kept()}/breaks.md`", self.prompts("build")[-1])

    def test_each_break_goes_back_once_and_the_run_goes_on(self):
        run = self.script_done(self.qa(self.to_review()), "k1")
        run = self.again(run, "tree2", "k1")
        self.assertEqual((run.current["id"], run.stands), ("ai-review", "working"))
        self.assertIn("break k1", self.report())
        self.assertEqual(len(self.prompts("build")), 2)

    def test_new_breaks_from_each_fix_cannot_loop_it(self):
        run = self.script_done(self.qa(self.to_review()), "k1")
        run = self.again(run, "tree2", "k2")
        self.assertEqual(run.current["id"], "build")
        run = self.again(run, "tree3", "k3")
        self.assertEqual((run.current["id"], run.stands), ("ai-review", "working"))
        self.assertEqual(len(self.prompts("build")), 3)

    def test_it_takes_no_round_from_the_review(self):
        run = self.script_done(self.qa(self.to_review()), "k1")
        self.assertEqual(run.loops.get("ai-review", 0), 0)


if __name__ == "__main__":
    unittest.main()
