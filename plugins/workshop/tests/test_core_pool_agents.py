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

from workshop import hidden  # noqa: E402
from workshop.engine_base import FULL_SUITE, NAMED_TESTS  # noqa: E402
from workshop.features.test_minutes import RUNNERS_ENV, guarded, unpooled  # noqa: E402
from workshop.tools import LOCAL_SETTINGS, with_guard  # noqa: E402
import test_engine_proof  # noqa: E402  as modules, so their tests aren't collected here again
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
        self.write(self.flag, {})

    def write(self, path, settings):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(settings), encoding="utf-8")

    def call(self, hook, command):
        event = {"tool_name": "Bash", "tool_input": {"command": command}, "session_id": SESSION, "cwd": str(self.tmp)}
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

    def test_the_runners_of_the_repo_count(self):
        settings = {"env": {RUNNERS_ENV: json.dumps(["cargo test"])}}
        self.write(self.flag, settings)
        self.write(self.tmp / LOCAL_SETTINGS, settings)
        for hook in (self.fresh, self.resumed):
            with self.subTest(hook.__name__):
                self.assertEqual(hook("cargo test --all").returncode, 2)

    def test_each_way_to_run_a_test_is_found(self):
        runners = {"pytest", "bats", "unittest", "npm test"}
        for command, program in (
            (PLAIN, "pytest"),
            ("cd /w && timeout 600 uvx --with pytest-xdist pytest -n 4 tests/test_x.py", "pytest"),
            ("PYTHONPATH=. python3 -m unittest test_x", "unittest"),
            ("bats --jobs 16 tests/", "bats"),
            ("npm run test", "npm test"),
            ("bash -c 'cd /w && pytest -n 16'", "pytest"),
            ("workshop suite -- pytest a && pytest b", "pytest"),
            ("/w/tests/test_x.py", "test_x.py"),
            ("workshop suite -- pytest tests", ""),
            ("/a/workshop suite --files -- bats tests", ""),
            ("echo 'run pytest'", ""),
            ("bash -c 'echo pytest'", ""),
        ):
            with self.subTest(command):
                self.assertEqual(unpooled(command, runners), program)

    def test_the_commands_of_a_repo_make_only_their_own_guarded_a_test_run(self):
        """For each command: calls that run tests, then calls that don't."""
        for command, run, other in (
            ('dbt test --select "$TEST" --target ci', ("dbt test", "uv run dbt test -s x", "bash -c 'dbt test'"), ("dbt compile", "dbt run", "dbt ls", "dbt build")),
            ('dbt --debug test --select "$TEST"', ("dbt --debug test --select x",), ("dbt --debug compile",)),
            ('docker compose run --rm app pytest "$TEST"', ("docker compose run --rm app pytest -n 16 a", "docker compose run --rm app sh -c 'cd /w && pytest a'"), ("docker ps", "docker compose logs db", "docker compose run --rm app bash")),
            ('docker compose -f test.yml run --rm test ./run.sh "$TEST"', ("docker compose -f test.yml run --rm test ./run.sh a",), ("docker compose -f test.yml logs test", "docker compose -f test.yml run --rm test bash")),
            ('docker compose run app bash -c \'dbt test -s "$TEST"\'', ("docker compose run app bash -c 'dbt test'", "docker compose run app dbt test"), ("docker compose run app bash -c ls", "dbt test")),
            ('docker run -e T="$TEST" app ./run.sh', ("docker run -e T=a app ./run.sh",), ("docker run -e A=1 app ls",)),
            ('kubectl exec pod -- pytest "$TEST"', ("kubectl exec pod -- pytest a",), ("kubectl exec pod -- ls",)),
            ('uv run python manage.py test "$TEST"', ("python3 manage.py test a", "uv run manage.py test"), ("python manage.py makemigrations", "uv run python manage.py check")),
            ('export T="$TEST"; for t in "$T"; do dbt test -s "$TEST"; done', ("dbt test",), ("export A=1", "for f in a b; do cat $f; done")),
            ('npm --prefix web run e2e -- "$TEST"', ("npm --prefix web run e2e",), ("npm --prefix web run build", "npm install")),
            ('npm --prefix web test -- "$TEST"', ("npm --prefix web test",), ("npm --prefix web run build", "npm --prefix web ci")),
            ('node --import tsx --test "$TEST"', ("node --import tsx --test a.ts",), ("node --import tsx scripts/gen.ts", "node -v")),
            ('node --test -- "$TEST"', ("node --test a.js",), ("node build.js",)),
            ('ruby -Ilib -Itest "$TEST"', ("ruby -Ilib -Itest test/a_test.rb",), ("ruby -Ilib scripts/gen.rb",)),
            ('phpunit --colors=always tests --testdox --filter="$TEST"', ("phpunit --colors=always tests/a/FooTest.php",), ("phpunit --version",)),
            ('go test ./... -run "$TEST"', ("go test ./pkg", "go test -race ./..."), ("go build ./...", "go vet")),
            ('./run.sh "tests/unit-$TEST"', ("./run.sh tests/unit-a",), ("./run.sh tests/e2e-a",)),
            ('yarn workspace app test "$TEST"', ("yarn workspace app test a",), ("yarn workspace app build",)),
            ('npx vitest run "$TEST"', ("npx vitest a",), ("npx tsc",)),
            ('./check.sh "$TEST"', ("./check.sh a",), ("./other.sh a",)),
        ):
            for key, commands in (("test", {"test": command}), ("touched", {"touched": {"*": command.replace("$TEST", "{files}")}})):
                runners = set(guarded(commands))
                for call in run:
                    with self.subTest(command=command, key=key, runs=call):
                        self.assertNotEqual(unpooled(call, runners), "")
                for call in other:
                    with self.subTest(command=command, key=key, other=call):
                        self.assertEqual(unpooled(call, runners), "")

    def test_the_qa_command_makes_only_its_guarded_a_test_run(self):
        runners = set(guarded({"qa": ["./lint.sh", "cargo test --all", "npm run test:e2e", "npm --prefix web test", "npm --prefix tests run lint", "mvn -q test"]}))
        self.assertEqual([unpooled(call, runners) for call in ("cargo test a", "npm run test:e2e", "npm --prefix web test a", "mvn -q test")], ["cargo test", "npm run test:e2e", "npm --prefix web test", "mvn -q test"])
        for call in ("cargo build", "npm run lint", "./lint.sh", "npm --prefix web run build", "npm --prefix tests run lint", "mvn -q package"):
            with self.subTest(call):
                self.assertEqual(unpooled(call, runners), "")

    def test_a_call_with_the_options_of_a_repo_in_another_order_goes_through(self):
        """The limit in docs/reference/safety.md, "An agent's test commands"."""
        runners = set(guarded({"test": 'docker compose run --rm app ./run.sh "$TEST"'}))
        self.assertEqual([bool(unpooled(call, runners)) for call in ("docker compose run --rm app ./run.sh a", "docker compose run app --rm ./run.sh a", "docker compose run app ./run.sh a")], [True, False, False])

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
        hidden.command_file(self.kept(), "proof-hidden-0", "cores").write_text("40", encoding="utf-8")
        run = self.ran(run, "hidden-0", 0)
        hidden.command_file(self.kept(), "proof-hidden-1", "cores").write_text("50", encoding="utf-8")
        self.ran(run, "hidden-1", 0)
        said = self.file("proof.md")
        self.assertIn("Test runs waited for cores for 90 seconds.", said)
        self.assertTrue(said.rstrip().endswith("VERDICT: PASS"), said)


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
