"""`bin/workshop` starts both forms of `workshop acting-guard` without `__main__`, and they answer as the full start does: features/without_me.md."""

import isolation  # noqa: F401
import json
import os
import random
import shutil
import subprocess
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest import mock

from test_acting_commands import typed  # noqa: E402
from test_first_use import STOPPED  # noqa: E402
from workshop import acting_guard, short_paths, slow_calls  # noqa: E402
from workshop.features import first_use  # noqa: E402

PLUGIN = Path(__file__).resolve().parents[1]
PYTHON = "/usr/bin/python3"
BARE, LEAD = ["acting-guard"], ["acting-guard", "lead"]
STARTS = ("light", "full")
CONFIG = '[repos.r]\npath = "/r"\n'
ALLOW = CONFIG + '[agents]\nallow = ["workshop approve"]\n'
CONFIGS = (CONFIG, ALLOW, "agents = 5\n" + CONFIG, "not toml", None)
MAIN, RAN = "workshop.__main__", "workshop.ran_main"  # `RAN` marks a full start, where `__main__.py` runs under another name
SPY = "\nimport atexit, pathlib, sys\natexit.register(lambda: pathlib.Path(__file__).with_name('loaded').write_text(' '.join(sys.modules)))\n"
# Each answers a list of calls in one process, with the imports its start makes.
WORKER = """
import contextlib, io, json, sys
sys.path.insert(0, sys.argv[1])
if sys.argv[2] == "light":
    from workshop.acting_guard import main
    run = lambda words: main(words[1:])
else:
    from workshop.__main__ import main as run
answers = []
for words, said in json.load(sys.stdin):
    sys.stdin = io.StringIO(said)
    with contextlib.redirect_stderr(io.StringIO()) as err:
        answers.append([run(words), err.getvalue()])
print(json.dumps(answers))
"""


def commands(seed, count):
    """Commands made of the pieces that the rules of both forms look for."""
    pick = random.Random(seed)
    wholes = ["git status", "git  push origin", "workshop approve r/5", "workshop queue r/5", "workshop list", "workshop doctor", "gh issue edit 5 --add-label ai", "herdr pane send-keys w1:p1 y", "herdr agent prompt Principal hi", "cd /srv && cat x"]
    pieces = ["gh", "issue", "edit", "--add-label", "-l", "ai", "bug", "workshop", "approve", "retry", "--help", "r/5", "herdr", "pane", "send", "Principal", "w1:p1", "$HERDR_PANE_ID", "cd", "/srv", "cat", "&&", ";", "|", '"', "'", "\\\n", "$X", "env"]
    return [pick.choice(wholes) if pick.random() < 0.4 else pick.choice((" ", "  ")).join(pick.choices(pieces, k=pick.randint(1, 8))) for _ in range(count)]


class Start(unittest.TestCase):
    def setUp(self):
        self.home = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.config(CONFIG)
        (self.home / ".claude").mkdir()
        (self.home / ".claude" / "settings.local.json").write_text('{"permissions": {"deny": ["Bash(git push*)"]}}', encoding="utf-8")

    def config(self, text):
        (self.home / "config.toml").unlink(missing_ok=True)
        if text is not None:
            (self.home / "config.toml").write_text(text, encoding="utf-8")

    def env(self, state):
        kept = {key: value for key, value in os.environ.items() if key not in ("CLAUDECODE", "CLAUDE_PROJECT_DIR", "WORKSHOP_OUTER_STATE_ROOT")}
        return kept | {"HOME": str(self.home), "WORKSHOP_CONFIG": str(self.home / "config.toml"), "XDG_STATE_HOME": str(self.home / state), "HERDR_PANE_ID": "w1:p1"}

    def call(self, words, said, start="light", state="", plugin=PLUGIN):
        line = [str(plugin / "bin" / "workshop")] if start == "light" else [PYTHON, "-B", "-m", "workshop"]
        done = subprocess.run([*line, *words], input=said, env=self.env(state or start), cwd=plugin, capture_output=True)
        return done.returncode, done.stderr.decode(errors="replace")

    def event(self, command, session="s1", tool="Bash"):
        return json.dumps({"session_id": session, "tool_name": tool, "tool_input": {"command": command}, "cwd": str(self.home)}).encode()

    def run_agent(self, state, session="s1"):
        folder = self.home / state / "workshop" / "agent-settings" / "sessions"
        folder.mkdir(parents=True, exist_ok=True)
        (folder / f"{session}.guard").write_text('{"role": "run"}', encoding="utf-8")

    def copy(self, files=()):
        root = Path(tempfile.mkdtemp(dir=self.home))
        shutil.copytree(PLUGIN, root, ignore=shutil.ignore_patterns("__pycache__", "tests", "evals"), dirs_exist_ok=True)
        for name, text in dict(files).items():
            (root / "workshop" / name).write_text(text, encoding="utf-8")
        return root

    def test_a_light_start_loads_neither_main_nor_engine(self):
        root = self.copy()
        package = root / "workshop"
        (package / "__init__.py").write_text((package / "__init__.py").read_text(encoding="utf-8") + SPY, encoding="utf-8")
        (package / "__main__.py").write_text(f"import sys\nsys.modules['{RAN}'] = sys\n" + (package / "__main__.py").read_text(encoding="utf-8"), encoding="utf-8")
        self.run_agent("light")

        def loaded(words, command, start="light"):
            self.call(words, self.event(command), start, plugin=root)
            return set((package / "loaded").read_text(encoding="utf-8").split())

        self.assertIn(RAN, loaded(BARE, "git status", "full"))  # or the checks below prove nothing
        for words, command in ((BARE, "git status"), (LEAD, "git status"), (LEAD, "gh issue edit 5 --add-label ai")):
            with self.subTest(words=words, command=command):
                self.assertEqual(loaded(words, command) & {RAN, MAIN, "workshop.engine"}, set())
        self.assertNotIn("workshop.tools", loaded(LEAD, "git status"))
        for words, command in ((BARE, "workshop approve r/5"), (LEAD, "workshop list")):
            with self.subTest(words=words, command=command):
                self.assertEqual(loaded(words, command) & {RAN, MAIN}, set())
        self.assertIn(MAIN, loaded(LEAD, "workshop approve r/5"))  # the first use, for the help text
        self.assertEqual(loaded(LEAD, "workshop approve r/5") & {RAN, MAIN}, set())

    def test_one_list_of_calls_gets_one_answer_from_both_starts(self):
        calls = [  # each with the exit code of the bare form and of `lead`
            ("git status", 0, 0),
            ("herdr pane send-text w2:p1 x", 2, 0),
            (f"cd {self.home} && rm x", 0, 2),
            ("git  push origin", 2, 0),
            ("workshop list", 0, 0),
            ("workshop queue r/5", 2, 2),
            ("gh issue edit 5 --add-label ai", 0, 2),
            ("herdr agent prompt Principal hi", 2, 2),
            ("herdr pane send-keys w1:p1 y", 2, 2),
        ]
        for at in range(len(calls)):
            for start in STARTS:
                self.run_agent(f"bare-{start}", f"s{at}")

        def answer(one):
            at, words, start = one
            return self.call(words, self.event(calls[at][0], f"s{at}"), start, f"{words[-1].replace('acting-guard', 'bare')}-{start}")

        asked = [(at, words, start) for at in range(len(calls)) for words in (BARE, LEAD) for start in STARTS]
        with ThreadPoolExecutor(8) as pool:
            got = iter(pool.map(answer, asked))
            for command, *codes in calls:
                for code in codes:
                    light, full = next(got), next(got)
                    with self.subTest(command=command, code=code):
                        self.assertEqual(light, full)
                        self.assertEqual((light[0], light[1].startswith("Refused: ") or code == 0 or "first use" in light[1] or "Not run yet" in light[1]), (code, True), light[1])

    def test_both_starts_answer_alike_on_made_up_calls(self):
        pick = random.Random(1533)
        calls = [[pick.choice((BARE, LEAD)), self.event(command, pick.choice(("s1", "s2")), pick.choice(("Bash", "Bash", "Bash", "Read"))).decode()] for command in commands(1533, 300)]
        for at, config in enumerate(CONFIGS):
            self.config(config)
            answers = {}
            for start in STARTS:
                self.run_agent(f"{at}-{start}")
                done = subprocess.run([PYTHON, "-E", "-B", "-P", "-c", WORKER, str(PLUGIN), start], input=json.dumps(calls), env=self.env(f"{at}-{start}"), capture_output=True, text=True)
                self.assertEqual(done.returncode, 0, done.stderr)
                answers[start] = json.loads(done.stdout)
            for call, light, full in zip(calls, answers["light"], answers["full"], strict=True):
                self.assertEqual(light, full, (config, call))
            self.assertEqual({(words[-1], code) for (words, _), (code, _) in zip(calls, answers["light"])}, {(form, code) for form in ("acting-guard", "lead") for code in (0, 2)} - ({("lead", 0)} if config in ("not toml", None) else set()))

    def test_the_label_guard_answers_as_it_did_before_it_skipped_first_use(self):
        def old(event):
            return slow_calls.message(event) or short_paths.message(event) or first_use.message(event)

        compared = 0
        for at, command in enumerate(commands(7, 600)):
            event = json.loads(self.event(command, f"s{at % 3}"))
            if acting_guard.adds_label(command, {"ai"}) or acting_guard.drives_itself(command, {"HERDR_PANE_ID": "w1:p1"}, "Principal"):
                continue
            said = []
            for state, guard in (("old", lambda: old(event)), ("new", lambda: acting_guard.label_guard(json.dumps(event), {}))):
                with mock.patch.dict(os.environ, self.env(state), clear=True):
                    said.append(guard())
            self.assertEqual(*said, command)
            compared += 1
        self.assertGreater(compared, 200)

    def test_the_first_use_of_each_acting_command_reads_alike(self):
        event = self.event("; ".join(map(typed, STOPPED)))
        first, again = ([self.call(LEAD, event, start) for start in STARTS] for _ in range(2))
        self.assertEqual((first[0], again), (first[1], [(0, ""), (0, "")]))
        self.assertEqual(first[0][0], 2)
        for name in STOPPED:
            self.assertIn(f"Usage: workshop {name}", first[0][1])

    def test_input_that_is_no_json_object_is_refused(self):
        pick = random.Random(1533)
        inputs = [b"not json", b"\xff\xfe", b"[1]", b"null", b"  "]
        inputs += [json.dumps(pick.choice((pick.randint(-9, 9), True, "x" * pick.randint(0, 3), [json.loads(self.event("git status"))]))).encode() for _ in range(8)]
        inputs += [self.event("git status")[: pick.randint(1, 60)] for _ in range(8)]
        inputs += [b"\x80" + pick.randbytes(pick.randint(0, 40)) for _ in range(8)]
        asked = [(words, said) for words in (BARE, LEAD) for said in inputs]
        with ThreadPoolExecutor(8) as pool:
            for (words, said), (code, err) in zip(asked, pool.map(lambda one: self.call(*one), asked)):
                self.assertEqual((code, err[:9]), (2, "Refused: "), (words, said, err))
        for words in (BARE, LEAD):
            self.assertEqual(self.call(words, b"")[0], 0, words)

    def test_a_module_that_fails_to_load_is_refused(self):
        broken = ("def (\n", "raise SystemExit(0)\n", "raise SystemExit\n", "raise KeyboardInterrupt\n", "1 / 0\n", "raise MemoryError\n", "import no_such_module\n")
        both = ("__init__.py", "acting_guard.py", "short_paths.py", "slow_calls.py", "label_check.py", "pipeline.py")
        every = [(words, name, text) for words in (BARE, LEAD) for name in (*both, *(("session_token.py", "tools.py") if words == BARE else ("features/first_use.py",))) for text in broken]
        asked = random.Random(1533).sample(every, 30) + [(BARE, "tools.py", broken[0]), (LEAD, "features/first_use.py", broken[1])]

        def answer(one):
            words, name, text = one
            return self.call(words, self.event("workshop approve r/5"), plugin=self.copy({name: text}))

        with ThreadPoolExecutor(8) as pool:
            for one, (code, err) in zip(asked, pool.map(answer, asked)):
                self.assertEqual((code, err[:9]), (2, "Refused: "), (one, err))

    def test_the_config_sets_what_a_run_agent_may_run(self):
        self.run_agent("light")
        for config, approve, plain_lead in ((CONFIG, 2, 0), (ALLOW, 0, 0), ("not toml", 2, 2), (None, 2, 2)):
            self.config(config)
            with self.subTest(config=config):
                self.assertEqual(self.call(BARE, self.event("workshop approve r/5"))[0], approve)
                self.assertEqual(self.call(BARE, self.event("git status"))[0], 0)
                self.assertEqual(self.call(LEAD, self.event("git status"))[0], plain_lead)

    def test_a_broken_feature_file_leaves_the_guard_on(self):
        root = self.copy({"features/broken.py": "def (\n"})
        self.run_agent("light")
        self.assertEqual(self.call(BARE, self.event("workshop approve r/5"), plugin=root)[0], 2)
        self.assertEqual(self.call(BARE, self.event("git status"), plugin=root), (0, ""))

    def test_help_prints_the_usage(self):
        done = subprocess.run([str(PLUGIN / "bin" / "workshop"), "acting-guard", "--help"], env=self.env("light"), capture_output=True, text=True)
        self.assertEqual((done.returncode, done.stdout.startswith("Usage: workshop acting-guard")), (0, True), done.stderr)

    def test_a_light_start_writes_no_compiled_files(self):
        root = self.copy()
        for words in (BARE, LEAD):
            self.assertEqual(self.call(words, self.event("git status"), plugin=root), (0, ""))
            self.assertEqual(list(root.rglob("__pycache__")), [], words)


if __name__ == "__main__":
    unittest.main()
