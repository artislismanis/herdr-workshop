"""How the pool of cores reaches workshop's own test commands and those of its agents: docs/reference/safety.md, "An agent's test commands"."""

import isolation  # noqa: F401
import json
import os
import shlex
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from workshop import cores, hidden  # noqa: E402
from workshop.engine_base import FULL_SUITE, NAMED_TESTS  # noqa: E402
from workshop.features.test_minutes import check_config, unpooled  # noqa: E402
from workshop.tools import Tools, with_guard  # noqa: E402
from test_suite_line import until  # noqa: E402
import test_core_pool  # noqa: E402  as modules, so their tests aren't collected here again
import test_engine_proof  # noqa: E402
import test_engine_proof_hidden  # noqa: E402
import test_engine_steps  # noqa: E402
import test_second_check  # noqa: E402

PLUGIN = Path(__file__).resolve().parents[1]
WORKSHOP = str(PLUGIN / "bin" / "workshop")
PLAIN = "pytest -n 16 tests/test_x.py"
SESSION = "11111111-2222-3333-4444-555555555555"


class Guard(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.flag, self.state = self.tmp / "flag.json", self.tmp / "state" / "workshop"
        self.env = {**os.environ, "HOME": str(self.tmp), "XDG_STATE_HOME": str(self.tmp / "state"), "CLAUDE_PROJECT_DIR": str(self.tmp)}
        self.env.pop("WORKSHOP_CONFIG", None)
        self.cwd = self.tmp
        self.write(self.flag, {})

    def write(self, path, settings):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(settings), encoding="utf-8")

    def call(self, hook, command):
        event = {"tool_name": "Bash", "tool_input": {"command": command}, "session_id": SESSION, "cwd": str(self.cwd)}
        return subprocess.run(hook, input=json.dumps(event), env=self.env, capture_output=True, text=True, timeout=60)

    def fresh(self, command):
        """The hook that the flag settings of a new agent hold."""
        hook = with_guard({}, self.flag)["hooks"]["PreToolUse"][-1]["hooks"][0]["command"]
        return self.call([WORKSHOP, "acting-guard", shlex.split(hook)[2]], command)

    def resumed(self, command, role="run"):
        """The hook in the local settings, which is all a resume has."""
        if role:
            self.write(self.state / "agent-settings" / "sessions" / f"{SESSION}.guard", {"role": role, "grant": []})
        return self.call([WORKSHOP, "acting-guard"], command)

    def test_a_plain_test_command_is_refused_on_a_fresh_start_and_after_a_resume(self):
        for hook in (self.fresh, self.resumed):
            with self.subTest(hook.__name__):
                got = hook(PLAIN)
                self.assertEqual(got.returncode, 2, got.stderr)
                self.assertIn("`pytest` runs tests", got.stderr)
                self.assertIn("workshop suite --files -- <command>", got.stderr)

    def test_the_wrapped_form_and_other_commands_go_through(self):
        for hook in (self.fresh, self.resumed):
            for command in (f"workshop suite --files -- {PLAIN}", "git status", "grep -n pytest tests/test_x.py", "uv add pytest"):
                with self.subTest(hook=hook.__name__, command=command):
                    got = hook(command)
                    self.assertEqual((got.returncode, got.stderr), (0, ""))

    def test_your_own_session_is_left_alone_after_a_resume(self):
        self.assertEqual(self.resumed(PLAIN, role="").returncode, 0)

    def configure(self, text):
        path = self.tmp / ".config" / "workshop" / "config.toml"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")

    def repos(self, **runners):
        """A git repo for each name, with these `test_runners` in the config."""
        for name in runners:
            subprocess.run(["git", "init", "-q", str(self.tmp / name)], check=True)
            subprocess.run(["git", "-C", str(self.tmp / name), "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "--allow-empty", "-m", "x"], check=True)
        self.configure("".join(f'[repos.{name}]\npath = "~/{name}"\ntest_runners = {json.dumps(listed)}\n' for name, listed in runners.items()))

    def test_a_runner_in_the_config_is_refused_in_its_own_repo_alone(self):
        self.repos(web=["npx jest", "make test"], api=["go test"])
        tree = self.tmp / "tree"
        subprocess.run(["git", "-C", str(self.tmp / "web"), "worktree", "add", "-q", "--detach", str(tree)], check=True)
        for hook in (self.fresh, self.resumed):
            for folder, command, runner in (
                (self.tmp / "web", "npx jest a.test.js", "npx jest"),
                (tree, "make test", "make test"),  # the worktree of a run
                (self.tmp / "api", "go test ./...", "go test"),
                (self.tmp / "api", "make test", ""),
                (tree, "go test ./...", ""),
                (tree, "make build", ""),
                (tree, "workshop suite --files -- npx jest", ""),
                (self.tmp, "cd api && go test ./...", "go test"),  # in no repo, so each list counts
            ):
                with self.subTest(hook=hook.__name__, folder=folder.name, command=command):
                    self.cwd = folder
                    got = hook(command)
                    self.assertEqual(got.returncode, 2 if runner else 0, got.stderr)
                    self.assertIn(f"`{runner}` runs tests", got.stderr) if runner else self.assertEqual(got.stderr, "")

    def test_a_config_that_cannot_be_used_leaves_the_fixed_list(self):
        for text in ("[repos", '[repos.web]\ntest_runners = "npx jest"\n'):
            self.configure(text)
            with self.subTest(text):
                self.assertEqual(self.fresh(PLAIN).returncode, 2)
                got = self.fresh("npx jest")
                self.assertEqual(got.returncode, 0)
                self.assertIn("can't read test_runners", got.stderr)

    def test_a_runner_in_the_config_is_one_command_that_names_a_program(self):
        self.assertEqual(check_config({"repos": {"web": {"test_runners": ["npx jest", "bundle exec ruby -Itest"]}, "api": {}}}), "")
        for bad in ("npx jest", [1], [""], ["npx"], ["cd web && npx jest"], ["jest 'a"]):
            with self.subTest(bad=bad):
                self.assertIn("repos.web.test_runners must be a list", check_config({"repos": {"web": {"test_runners": bad}}}))

    def test_a_call_that_starts_with_the_words_of_a_listed_runner_is_found(self):
        for runner, calls, others in (
            ("npx jest", ("npx jest", "jest a.test.js", "timeout 60 node_modules/.bin/jest --ci", "sh -c 'cd web && npx jest'"), ("cat jest.config.js", "npx eslint .", "git commit -m 'npx jest'")),
            ("make test", ("make test", "make -j4 test"), ("make build",)),
            ("npm run e2e", ("npm run e2e -- a", "SPEC=a npm run e2e"), ("npm run build",)),
            ("python manage.py test", ("python3 manage.py test app",), ("python3 manage.py migrate",)),
            ("bundle exec ruby -Itest", ("bundle exec ruby -Itest test/a_test.rb",), ("bundle exec ruby scripts/gen.rb",)),
            ("docker compose run --rm app node --test", ("docker compose run --rm app node --test a.test.mjs",), ("docker compose run --rm app node scripts/build.js",)),
            ("bash scripts/check.sh", ("bash scripts/check.sh a",), ("bash scripts/build.sh",)),
        ):
            for command, found in ((*((one, runner) for one in calls), *((one, "") for one in others))):
                with self.subTest(runner=runner, command=command):
                    self.assertEqual(unpooled(command, [runner]), found)

    def test_any_other_runner_goes_through(self):
        """The limit in docs/reference/safety.md, "An agent's test commands"."""
        for hook in (self.fresh, self.resumed):
            for command in ("cargo test --all", "make test", "bash run-tests.sh"):
                with self.subTest(hook=hook.__name__, command=command):
                    got = hook(command)
                    self.assertEqual((got.returncode, got.stderr), (0, ""))

    def test_each_way_to_run_a_test_is_found(self):
        for command, program in (
            (PLAIN, "pytest"),
            ("cd /w && timeout 600 uvx --with pytest-xdist pytest -n 4 tests/test_x.py", "pytest"),
            ("PYTHONPATH=. python3 -m unittest test_x", "unittest"),
            ("bats --jobs 16 tests/", "bats"),
            ("npm run test", "npm test"),
            ("bash -c 'cd /w && pytest -n 16'", "pytest"),
            ("timeout 60 sh -ec \"bash -lc 'bats tests'\"", "bats"),
            ("workshop suite -- pytest a && pytest b", "pytest"),
            ("/w/tests/test_x.py", "test_x.py"),
            ("workshop suite -- pytest tests", ""),
            ("/a/workshop suite --files -- bats tests", ""),
            ("echo 'run pytest'", ""),
            ("bash -c 'echo pytest'", ""),
        ):
            with self.subTest(command):
                self.assertEqual(unpooled(command), program)

    def test_each_prompt_on_a_full_suite_says_how_to_run_named_files(self):
        for text in (FULL_SUITE, NAMED_TESTS, (PLUGIN.parents[1] / "claude" / "rules" / "workbench.md").read_text(encoding="utf-8")):
            self.assertIn("workshop suite --files -- <command>", text)
        said = [path for path in (PLUGIN / "workshop" / "prompts").glob("*.md") if "workshop suite -- <command>" in path.read_text(encoding="utf-8")]
        self.assertGreater(len(said), 15)
        for path in said:
            with self.subTest(path.name):
                self.assertIn(FULL_SUITE, path.read_text(encoding="utf-8"))


class Qa(unittest.TestCase):
    setUp, at_qa = test_engine_steps.Commands.setUp, test_engine_steps.Commands.at_qa

    def test_qa_with_touched_takes_cores_and_no_place_in_the_line(self):
        asked = []
        real = self.tools.start_command
        self.tools.start_command = lambda *args, **more: asked.append((more.get("line") is not None, more.get("full"))) or real(*args, **more)
        run = self.at_qa({"qa": "x"})
        files = self.engine.store.files(run)
        run.commands = {"qa": "x", "touched": {"*.bats": "bats {files}"}}
        self.tools.listed = lambda work, pattern: []
        self.engine._start_step_command(run, run.current, files / "qa.md", files / "qa.exit")
        self.assertEqual(asked, [(True, True), (True, False)])

    def test_a_qa_that_waits_for_cores_is_not_behind_a_full_suite(self):
        run = self.at_qa({"qa": "x"})
        files = self.engine.store.files(run)
        (files / "qa.line").write_text("", encoding="utf-8")
        self.assertTrue(self.engine.qa_waits(run))
        (files / "qa.cores").write_text("", encoding="utf-8")
        self.assertFalse(self.engine.qa_waits(run))


class RealQa(test_core_pool.Pool):
    """The engine starts the real command, in a pool of its own."""

    def start(self, touched):
        case = test_engine_steps.Commands("at_qa")
        case.setUp()
        self.engine, tools = case.engine, case.tools
        env = mock.patch.dict(os.environ, self.env, clear=True)
        env.start()
        self.addCleanup(env.stop)
        run = case.at_qa({"qa": "x"})
        run.commands = {"qa": "echo ran; exit 1"} | ({"touched": {"*.bats": "bats {files}"}} if touched else {})
        tools.listed = lambda work, pattern: []
        tools.start_command = lambda *args, **more: Tools().start_command(*args[:4], "true", **more)
        self.files = self.engine.store.files(run)
        self.finished = self.engine.store.record(run, "qa.exit")
        self.engine._start_step_command(run, run.current, self.files / "qa.md", self.finished)
        return run

    def ended(self, run):
        """Its report, once it failed and the run went back to the builder."""
        until(lambda: self.finished.exists() and self.finished.read_text(encoding="utf-8"))
        self.assertEqual(self.finished.read_text(encoding="utf-8"), "1\n")
        self.assertEqual(self.engine.advance(run).current["id"], "work")
        return (self.files / "qa.md").read_text(encoding="utf-8")

    def test_a_qa_that_waits_for_cores_and_fails_says_so_in_its_report(self):
        for touched in (False, True):
            with self.subTest(touched=touched):
                name = f"busy-{touched}"
                self.hold(name)
                self.has(name)
                run = self.start(touched)
                until((self.files / "qa.cores").exists)
                self.assertFalse(self.finished.exists())
                self.release(name)
                said = self.ended(run)
                self.assertRegex(said, r"Test runs waited for cores for \d+ seconds\.")
                self.assertIn("ran\n", said)

    def test_a_qa_whose_pool_cannot_be_made_or_opened_fails_and_names_the_path(self):
        pool = self.home / ".local" / "state" / "workshop-suite" / cores.POOL
        pool.parent.mkdir(parents=True)
        pool.write_text("in the way", encoding="utf-8")
        for touched in (False, True):
            with self.subTest("not made", touched=touched):
                said = self.ended(self.start(touched))
                self.assertIn(str(pool), said)
                self.assertNotIn("ran\n", said)
        pool.unlink()
        (pool / "lock").mkdir(parents=True)
        with self.subTest("not opened"):
            said = self.ended(self.start(True))
            self.assertIn(str(pool / "lock"), said)
            self.assertNotIn("ran\n", said)


class Proof(test_engine_proof.Proving):
    def test_each_test_command_of_proof_takes_cores_and_no_place_in_the_line(self):
        asked = []
        real = self.tools.start_command
        self.tools.start_command = lambda *args, **more: asked.append((more.get("line") is not None, more.get("full"))) or real(*args, **more)
        self.proved(1, 0)  # hidden and finding tests start through the same call
        self.assertEqual([one for one in asked if one[1] is False], [(True, False), (True, False)])

    def test_a_long_wait_for_cores_is_no_time_against_the_limit_of_a_proof_run(self):
        run = self.to_proof()
        started = self.kept() / "proof-base.line"
        started.write_text("", encoding="utf-8")  # no core is free
        run = self.past_the_limit(run)
        self.assertEqual((run.current["id"], run.phase, self.tools.stopped), ("proof", "proof-base", []))
        started.write_text(str(self.now), encoding="utf-8")
        self.past_the_limit(run)
        self.assertEqual(self.tools.stopped, [4242])

    def test_the_proof_report_says_how_long_its_runs_waited_for_cores(self):
        run = self.to_proof()
        (self.kept() / "proof-base.cores").write_text("90", encoding="utf-8")
        run = self.ran(run, "base", 1)
        self.ran(run, "head", 0)
        said = self.file("proof.md")
        self.assertIn("Test runs waited for cores for 90 seconds.", said)
        self.assertTrue(said.rstrip().endswith("VERDICT: PASS"), said)


class AgentStep(test_engine_proof.Proving):
    def test_the_report_of_an_agent_step_says_it_waited_for_cores_and_keeps_its_verdict(self):
        run = self.start()
        self.tools.statuses["ws-fd420d-de-1"] = "working"
        run = self.engine.advance(run)
        self.tools.cored = [(self.now, self.now + 3600)]
        self.tools.lined = list(self.tools.cored)
        self.now += 3600  # past twice the limit of the step, but for the wait
        run = self.engine.advance(run)
        self.assertEqual(run.stands, "working")
        run = self.finish_agent(run, "ws-fd420d-de-1", "tasks", "Bug: no\nVERDICT: READY\n")
        self.assertIn("## Waiting for cores\n\nTest runs waited for cores for 60 minutes.\n", self.file("tasks.md"))
        self.assertNotEqual(run.current["id"], "tasks")

    def waits(self, seconds):
        self.tools.cored.append((self.now, self.now + seconds))
        self.now += seconds

    def test_a_step_that_ended_before_the_first_look_at_its_agent_says_it_waited(self):
        run = self.start()
        self.waits(90)
        run = self.finish_agent(run, "ws-fd420d-de-1", "tasks", "Bug: no\nVERDICT: READY\n")
        self.assertIn("Test runs waited for cores for 90 seconds.", self.file("tasks.md"))
        self.assertNotEqual(run.current["id"], "tasks")

    def test_a_wait_before_a_question_is_in_the_report_and_not_in_that_of_the_next_step(self):
        run = self.start()
        self.waits(90)
        (self.kept() / "ask.md").write_text("Ask: Which one?\nWhy now: It matters.\nOption 1: Yes. Fine.\nRecommendation: 1, as it is fine.\n", encoding="utf-8")
        self.tools.statuses["ws-fd420d-de-1"] = "idle"
        run = self.engine.advance(run)
        self.assertEqual(run.stands, "wait")
        self.now += 10
        run = self.engine.answer(run, "Yes")
        self.now += 10
        run = self.finish_agent(run, "ws-fd420d-de-1", "tasks", "Bug: no\nVERDICT: READY\n")
        self.assertIn("Test runs waited for cores for 90 seconds.", self.file("tasks.md"))
        self.now += 10
        self.finish_agent(run, run.step_agent, "build", test_engine_proof.built())
        self.assertNotIn("waited for cores", self.file("build.md"))


class HiddenTests(test_engine_proof_hidden.Hidden):
    def test_the_proof_of_work_that_is_no_bug_says_how_long_its_hidden_tests_waited(self):
        run = self.to_proof()
        hidden.command_file(self.kept(), "proof-hidden", "cores").write_text("90", encoding="utf-8")  # one wait, for all of them
        self.both(run)
        said = self.file("proof.md")
        self.assertEqual(said.count("Test runs waited for cores"), 1, said)
        self.assertIn("Hidden tests: Test runs waited for cores for 90 seconds.", said)
        self.assertTrue(said.rstrip().endswith("VERDICT: PASS"), said)

    def test_the_report_says_nothing_of_a_wait_that_did_not_happen(self):
        self.both(self.to_proof())
        self.assertNotIn("waited for cores", self.file("proof.md"))


class SecondCheck(test_second_check.Checks):
    """Its report counts only as its agent left it, and the line on the wait comes after that."""

    def waited(self, text, later=""):
        self.delivery()
        self.tick()
        (check,) = self.checks()
        self.tools.cored = [(self.now, self.now + 90)]
        self.now += 90
        report = self.engine.store.files(check) / "check.md"
        report.write_text(text, encoding="utf-8")
        self.tools.turn_over = report.stat().st_ctime
        if later:
            self.change_later(report, later)
        self.tools.statuses[check.step_agent] = "idle"
        time.sleep(0.02)  # past one step of the clock that stamps a file
        return self.engine.advance(check), report

    def test_a_check_that_waited_says_so_and_its_verdict_counts(self):
        for text, verdict in ((test_second_check.SAFE, "safe"), (test_second_check.NOT_SAFE, "not safe")):
            with self.subTest(verdict):
                self.setUp()
                check, report = self.waited(text)
                self.assertIn("Test runs waited for cores for 90 seconds.", report.read_text(encoding="utf-8"))
                self.assertEqual((check.reason_code, self.verdicts()["o/r#9"]["verdict"]), ("", verdict))

    def test_a_check_that_waited_and_changed_after_its_turn_gives_no_verdict(self):
        check, _ = self.waited(test_second_check.NOT_SAFE, later=test_second_check.SAFE)
        self.assertEqual(check.stands, "stop")
        self.assertIn("changed after its agent ended the turn", check.reason)
        self.assertNotIn("verdict", self.verdicts()["o/r#9"])

    def test_a_check_changed_after_workshop_added_its_line_gives_no_verdict(self):
        note = self.engine._note_cores

        def then_changed(run, report):
            note(run, report)
            report.write_text(report.read_text(encoding="utf-8").replace("NOT_SAFE", "SAFE"), encoding="utf-8")

        with mock.patch.object(self.engine, "_note_cores", then_changed):
            check, _ = self.waited(test_second_check.NOT_SAFE)
        self.assertEqual(check.stands, "stop")
        self.assertIn("changed after its agent ended the turn", check.reason)


if __name__ == "__main__":
    unittest.main()
