"""A saved process number counts only with the start time saved beside it, as another process can get the number."""

import isolation  # noqa: F401
import ast
import contextlib
import json
import os
import random
import select
import signal
import subprocess
import sys
import unittest
from pathlib import Path
from unittest import mock

PLUGIN = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PLUGIN))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from workshop import tools as workshop_tools, transcripts  # noqa: E402
from workshop.tools import Tools  # noqa: E402
from fakes import Case  # noqa: E402
from test_engine_proof import Proving  # noqa: E402
from test_panel import Panel  # noqa: E402

# Names itself after its first line of input, ignores TERM and stays.
NAMED = "import signal, sys, time; signal.signal(signal.SIGTERM, signal.SIG_IGN); print('up', flush=True); name = sys.argv[1]; sys.stdin.readline(); open('/proc/self/comm', 'w').write(name); print('ready', flush=True); time.sleep(30)"
STUBBORN = "trap '' TERM; echo ready; sleep 30"


def end(pid):
    with contextlib.suppress(ProcessLookupError):
        os.killpg(pid, signal.SIGKILL)
    with contextlib.suppress(ChildProcessError):
        os.waitpid(pid, 0)


def spawn(case, argv, **how):
    """A process in a group of its own, once it has said it's ready."""
    process = subprocess.Popen(argv if isinstance(argv, list) else ["sh", "-c", argv], stdout=subprocess.PIPE, start_new_session=True, text=True, **how)
    case.addCleanup(process.stdout.close)
    case.addCleanup(end, process.pid)
    case.assertTrue(process.stdout.readline())
    return process


def stop(case, pid, grace=0.2, **how):
    """Stops it, and waits for the later kill to have had its turn. Says whether there was one."""
    made, real = [], subprocess.Popen

    def popen(*args, **options):
        made.append(real(*args, **options))
        return made[-1]

    with mock.patch("subprocess.Popen", popen):
        Tools().stop_command(pid, grace, **how)
    for later in made:
        case.assertEqual(later.wait(30), 0)
    return bool(made)


def lives(case, process):
    with case.assertRaises(subprocess.TimeoutExpired):
        process.wait(0.5)


def all_gone(process):
    """Whether everything holding the process's output has ended."""
    while select.select([process.stdout], [], [], 10)[0]:
        if not os.read(process.stdout.fileno(), 100):
            return True
    return False


def real_starts(case):
    """The stand-in tools start a real command, with nothing to wake after it."""

    def start(command, work, output, finished, then="", **how):
        pid, begun = Tools().start_command("sleep 30", work, output, finished)
        case.addCleanup(end, pid)
        return pid, begun

    case.tools.start_command = start


class Real(unittest.TestCase):
    def test_a_live_process_with_another_start_time_is_not_the_saved_one(self):
        process = spawn(self, STUBBORN)
        begun = transcripts.started(process.pid)
        self.assertEqual([Tools().running(process.pid, saved) for saved in (begun, "", "1")], [True, True, False])
        self.assertTrue(Tools().running(process.pid))

    def test_a_wrong_start_time_sends_no_signal(self):
        process = spawn(self, "echo ready; sleep 30")
        self.assertFalse(stop(self, process.pid, started="1"))
        lives(self, process)

    def test_the_right_start_time_ends_a_command_and_all_it_started(self):
        process = spawn(self, "sleep 30 & echo ready; wait")
        self.assertTrue(stop(self, process.pid, started=transcripts.started(process.pid)))
        self.assertTrue(all_gone(process))

    def test_the_later_kill_leaves_a_number_that_went_to_another_process(self):
        process = spawn(self, STUBBORN)
        with mock.patch.object(transcripts, "another", return_value=False):  # the first check passes, and the later one reads /proc
            self.assertTrue(stop(self, process.pid, started="1"))
        lives(self, process)

    def test_the_children_of_an_ended_command_are_still_ended(self):
        for name, trap, grace in (("first signal", "", 20), ("later kill", "trap '' TERM; ", 0.2)):
            with self.subTest(name):
                process = spawn(self, f"{trap}sleep 30 & echo ready; read go", stdin=subprocess.PIPE)
                begun = transcripts.started(process.pid)
                process.stdin.close()
                process.wait(10)
                self.assertEqual(transcripts.started(process.pid), "")
                Tools().stop_command(process.pid, grace, started=begun)
                self.assertTrue(all_gone(process))

    def test_a_name_with_a_space_a_bracket_or_a_new_line_still_matches(self):
        for name in ("a b", "a) S 1 (b", "a\nb"):
            with self.subTest(name):
                process = spawn(self, [sys.executable, "-c", NAMED, name], stdin=subprocess.PIPE)
                self.addCleanup(process.stdin.close)
                begun = transcripts.started(process.pid)  # read before it takes the name
                process.stdin.write("go\n")
                process.stdin.flush()
                self.assertEqual(process.stdout.readline(), "ready\n")
                self.assertEqual(Path(f"/proc/{process.pid}/comm").read_text(encoding="utf-8"), f"{name}\n")
                self.assertEqual((transcripts.started(process.pid), Tools().running(process.pid, begun)), (begun, True))
                self.assertTrue(stop(self, process.pid, started=begun))
                self.assertEqual(process.wait(10), -signal.SIGKILL)  # it ignores TERM, so both checks matched


class Started(Case):
    def command(self, text):
        files = self.root / "out"
        files.mkdir(exist_ok=True)
        pid, begun = Tools().start_command(text, self.root, files / "log", files / "exit")
        self.addCleanup(end, pid)
        return pid, begun

    def test_the_start_time_given_back_is_the_one_in_proc(self):
        pid, begun = self.command("sleep 30")
        self.assertTrue(begun)
        self.assertEqual(begun, transcripts.started(pid))

    def test_a_command_that_ends_at_once_still_has_one(self):
        self.assertTrue(all([self.command("true")[1] for _ in range(50)]))

    def test_a_start_time_that_cant_be_read_is_empty(self):
        with mock.patch.object(transcripts, "started", return_value=""):
            self.assertEqual(self.command("true")[1], "")


class Saved(Case):
    STEPS = {"name": "x", "steps": [{"id": "work", "kind": "agent", "prompt": "build.md"}, {"id": "qa", "kind": "command", "verdict": ["PASS", "FAILED"], "minutes": 5}, {"id": "after", "kind": "gate", "report": "qa"}]}

    def at_qa(self, commands):
        run = self.engine.start("r", "1", self.root, "main", self.STEPS, self.source, commands=commands)
        run.step, run.phase = 1, ""
        return self.engine.advance(run)

    def load(self):
        return self.engine.store.load("r", "1")

    def test_a_preflight_and_then_qa_each_save_their_own_start_time(self):
        real_starts(self)
        run = self.at_qa({"qa": "x", "preflight": "login"})
        first = (run.command_pid, run.command_started)
        self.assertEqual((run.preflighting, run.command_started), (True, transcripts.started(run.command_pid)))
        self.engine.store.record(run, "qa.preflight").write_text("0\n", encoding="utf-8")
        self.engine.advance(run)
        run = self.load()
        self.assertFalse(run.preflighting)
        self.assertNotEqual(run.command_pid, first[0])
        self.assertEqual(run.command_started, transcripts.started(run.command_pid))

    def test_a_qa_whose_number_went_to_another_program_stops_and_leaves_it_alive(self):
        run = self.at_qa({"qa": "x"})
        other = spawn(self, "echo ready; sleep 30")
        run.command_pid, run.command_started = other.pid, "1"  # set by hand, so the test also runs on code with no `set_command`
        run.ruled["qa:process died"] = 1  # the rule has had its go
        self.tools.running, self.tools.stop_command = Tools().running, Tools().stop_command
        run = self.engine.advance(run)
        self.assertEqual(run.stands, "stop")
        self.assertIn("process died without an exit code", run.reason)
        lives(self, other)

    def test_a_run_saved_with_no_start_time_is_read_and_stopped_as_before(self):
        run = self.at_qa({"qa": "x"})
        process = spawn(self, "echo ready; sleep 30")
        run.set_command(process.pid)
        self.engine.save(run)
        path = self.engine.store.path("r", "1")
        saved = json.loads(path.read_text(encoding="utf-8"))
        del saved["command_started"]
        path.write_text(json.dumps(saved), encoding="utf-8")
        self.tools.running = Tools().running
        self.tools.stop_command = lambda pid, **how: Tools().stop_command(pid, 0.1, **how)
        (self.engine.store.files(run) / "qa.line").write_text(str(self.now), encoding="utf-8")  # its turn in line came now
        self.assertEqual(self.engine.advance(self.load()).stands, "working")
        lives(self, process)
        self.now += 301
        self.engine.advance(self.load())
        self.assertEqual(process.wait(10), -signal.SIGTERM)

    def test_a_saved_start_time_loads_with_the_same_number(self):
        made = random.Random(1490)
        run = self.at_qa({"qa": "x"})
        for _ in range(200):
            pid, begun = made.randrange(2**22), made.choice(["", str(made.randrange(10**12))])
            waiting = {f"reviewer-{n}": {"model": "sonnet", "pid": made.randrange(2**22), "started": str(made.randrange(10**12))} for n in range(2, 2 + made.randrange(3))}
            run.set_command(pid, begun)
            run.panel = {"waiting": waiting, "done": True}
            self.engine.save(run)
            found = self.load()
            self.assertEqual((found.command_pid, found.command_started, found.panel["waiting"]), (pid, begun, waiting))

    def test_a_saved_start_time_always_belongs_to_the_number_beside_it(self):
        made = random.Random(1490)
        run = self.at_qa({"qa": "x"})
        for _ in range(200):
            given = made.choice([(), (made.randrange(2**22),), (made.randrange(2**22), str(made.randrange(10**12)))])
            run.set_command(*given)
            self.assertEqual((run.command_pid, run.command_started), (*given, *(0, "")[len(given) :]))
        # Holds for each place in the code only while each goes through `set_command`.
        assigned = [path.name for path in (PLUGIN / "workshop").rglob("*.py") for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))) if isinstance(node, ast.Attribute) and isinstance(node.ctx, ast.Store) and node.attr in ("command_pid", "command_started")]
        self.assertEqual(assigned, ["store.py", "store.py"])


class NeverTaken(unittest.TestCase):
    def test_no_process_with_another_start_time_is_taken_for_the_saved_one(self):
        made, tools = random.Random(1490), Tools()
        for _ in range(500):
            times = ["", *(str(made.randrange(10**12)) for _ in range(2))]
            saved, now = made.choice(times), made.choice(times)
            same = not (saved and now and saved != now)
            with mock.patch.object(transcripts, "started", return_value=now), mock.patch("os.kill"), mock.patch("os.killpg") as signalled, mock.patch("subprocess.Popen") as later, mock.patch("time.sleep"):
                self.assertEqual(tools.running(99, saved), same, (saved, now))
                tools.stop_command(99, 1, started=saved)
                self.assertEqual((signalled.called, later.called), (same, same), (saved, now))
                signalled.reset_mock()
                workshop_tools.kill_after(99, 1, saved)
                self.assertEqual(signalled.called, same, (saved, now))


class Grace(unittest.TestCase):
    def stopped(self, *given, **how):
        """The signals sent and the helpers started, with no real process touched."""
        with mock.patch("os.killpg") as signalled, mock.patch("subprocess.Popen") as later:
            try:
                Tools().stop_command(99, *given, **how)
            except ValueError:
                self.assertEqual((signalled.called, later.called), (False, False), given)
                return None
        return [float(call.args[0][-2]) for call in later.call_args_list]

    def test_a_grace_over_five_minutes_is_refused_before_anything_is_done(self):
        self.assertEqual(self.stopped(300), [300.0])
        for grace in (300.001, 301, 10**9, float("inf"), float("nan")):
            with self.subTest(grace=grace):
                self.assertIsNone(self.stopped(grace))

    def test_no_helper_ever_waits_over_five_minutes(self):
        made = random.Random(1760)
        for _ in range(500):
            grace = made.choice([made.uniform(0, 600), made.randrange(10**12), 300])
            self.assertEqual(self.stopped(grace), [float(grace)] if grace <= 300 else None, grace)

    def test_the_start_time_is_taken_by_name_alone(self):
        with self.assertRaises(TypeError):
            self.stopped(1, "12345")


class Proof(Proving):
    def test_the_test_command_saves_its_start_time(self):
        real_starts(self)
        run = self.to_proof()
        saved = self.engine.store.load(run.repo, run.key)
        self.assertEqual(saved.phase, "proof-base")
        self.assertTrue(saved.command_started)
        self.assertEqual(saved.command_started, transcripts.started(saved.command_pid))


class Reviewers(Panel):
    def test_each_reviewer_is_saved_with_its_start_time(self):
        self.first_done()
        waiting = self.engine.store.load("repo", "DE-1").panel["waiting"]
        self.assertEqual([(one["pid"], one["started"]) for one in waiting.values()], [(5001, "began-5001"), (5002, "began-5002")])

    def test_one_saved_with_no_start_time_is_read_and_stopped_as_before(self):
        self.first_done()
        process = spawn(self, "echo ready; sleep 30")
        path = self.engine.store.path("repo", "DE-1")
        saved = json.loads(path.read_text(encoding="utf-8"))
        saved["panel"]["waiting"] = {"reviewer-2": {"model": "sonnet", "pid": process.pid}}
        path.write_text(json.dumps(saved), encoding="utf-8")
        self.tools.running = Tools().running
        self.tools.stop_command = lambda pid, **how: Tools().stop_command(pid, 0.1, **how)
        self.assertIn("reviewer-2", self.tick().panel["waiting"])
        self.now += saved["panel"]["limit"]
        self.assertEqual(self.tick().panel["waiting"], {})
        self.assertEqual(process.wait(10), -signal.SIGTERM)


if __name__ == "__main__":
    unittest.main()
