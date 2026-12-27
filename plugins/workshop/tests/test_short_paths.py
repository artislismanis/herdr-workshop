"""The hook of the Principal on a short path after a `cd`."""

import isolation  # noqa: F401
import json
import os
import random
import re
import shlex
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

PLUGIN = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PLUGIN))

from test_principal_never_builds import DOCS, section  # noqa: E402
from workshop import transcripts  # noqa: E402
from workshop.tools import principal_brief  # noqa: E402

STOPPED = {
    "cd /w && sed -n '1,9p' tools.py": ["tools.py -> /w/tools.py"],
    "cd /w; sed -i 's/a/b/' tools.py": ["tools.py -> /w/tools.py"],
    "cd /w\necho x > out.txt 2>>log": ["out.txt -> /w/out.txt", "log -> /w/log"],
    "cd /w && cp -r a b/ && mv -S .bak c d && rm -f -- -e": ["a -> /w/a", "b/ -> /w/b/", "c -> /w/c", "d -> /w/d", "-e -> /w/-e"],
    "cd /a && rm f; cd /b || exit 1; rm f": ["f -> /a/f", "f -> /b/f"],
    "cd sub && sed -e 1p ../f; sed -nf s.sed g": ["../f -> /start/sub/../f", "s.sed -> /start/sub/s.sed", "g -> /start/sub/g"],
    "cd /a; (cd /b && rm f) > out; rm g": ["f -> /b/f", "out -> /a/out", "g -> /a/g"],
    "S=/s; cd $S/c && rm f $S/g": ["f -> /s/c/f"],
    "cd /w && cp 'my file' \"it's\" файл *.log \"x-$n\" .": ["'my file' -> '/w/my file'", "\"it's\" -> " + shlex.quote("/w/it's"), "файл -> /w/файл", "*.log -> /w/*.log", '"x-$n" -> /w/"x-$n"', ". -> /w/."],
    "cd /not/there; mkdir -p x && rm ./x/y": ["./x/y -> /not/there/x/y"],
    "cd /w; x=$(sed -n '1p' f) > o": ["f -> /w/f", "o -> /w/o"],
    "cd ~/w && rm f": [f"f -> {Path.home()}/w/f"],
    "cd /w && cat <<'E' > o\ncd /z; rm q\nE\nrm f": ["o -> /w/o", "f -> /w/f"],
    "cd /w || { echo no; exit 1; }; rm f": ["f -> /w/f"],
    "cd /w || (rm f); rm g": ["g -> /w/g"],
    "cd /a || true && cd /b && rm f": ["f -> /b/f"],
    "cd /w && cp -rtout a; mv --target-directory='o p' b": ["-rtout -> -rt/w/out", "a -> /w/a", "--target-directory='o p' -> --target-directory='/w/o p'", "b -> /w/b"],
    "cd /w && sed -nfx.sed f; sed --file=\"x$n\" g": ["-nfx.sed -> -nf/w/x.sed", "f -> /w/f", '--file="x$n" -> --file=/w/"x$n"', "g -> /w/g"],
}

PASSED = [
    "sed -n 1p tools.py", "sed -i s/a/b/ tools.py", "echo x > out; echo y >> out", "cp a b",
    "cd /w && sed -n 1p /w/f && sed -i s/a/b/ ~/f && cp /a /b > /dev/null 2>&1", "cd /w && ls -l f; mkdir d; echo x >&2", "cd /w; rm $X/f \"$Y\"",
    "cd /w; rm 'f", "cd /w; for f in a; do rm f; done", "cd /w; if true; then rm f; fi", "true || cd /w; rm f", "cd - && rm f", "cd $(pwd) && rm f",
    "cd $X && rm f", "S=/s; S=/t; cd $S && rm f", "S=/s; read S; cd $S && rm f", "true && cd /w; rm f", "cd /w | cat; rm f", "cd /w & rm f",
    "{ cd /w; } > o; rm f", "cd /w; command cd /v; rm f", "cd /w; [[ a > b ]]", "cd /w; (( a > b ))", "cd -P /w; rm f",
    'git commit -m "cd /a; rm b"', "cat <<E\ncd /a\nrm b\nE",
    "x && cd /w && (ls; true); rm f", "S=/s | cat; cd $S && rm f",
    # After || the `cd` failed or never ran.
    "cd /w || rm f", "cd /a; x && cd /b || rm f", "cd /w || (rm f)", "cd /w || { echo no; rm f; }", "cd /w || x && rm f", "cd /w || echo $(rm f)",
    # A folder or a home that only the shell knows.
    "cd ~- && rm f", "cd ~+; rm f", "cd ~bob && rm f", "cd '-' && rm f", "cd +1 && rm f", "HOME=/x; cd ~/w && rm f", "read HOME; cd ~ && rm f", "CDPATH=/x; cd sub && rm f",
    # A variable set twice, by the shell or by a line that may not run.
    "S=/s; read -p 'a;b' S; cd $S; rm f", "S=/s; read -r \\\n S; cd $S; rm f", "S=/s; declare -n R=S; R=/t; cd $S; rm f", "S=/s; printf -vS /t; cd $S; rm f",
    "REPLY=/s; read; cd $REPLY; rm f", "x || { true; S=/s; }; cd $S && rm f", "IFS=/; S=/s; cd $S && rm f", "S=/a:~/b; cd $S && rm f",
    "cd /w && cp -t/out /a", "cd /w && sed --file=- /w/f", "cd /w; cp \"--suffix=$n\" /a /b",
]


def guard(command: str, cwd: object = "/start", inputs: dict | None = None, config: str = "", args: tuple[str, ...] = ("lead",), **fields: object) -> tuple[int, str]:
    """`workshop acting-guard lead` as Claude Code runs it, with no config of the person's. `inputs` adds to the tool's input, and `fields` to the event."""
    with tempfile.TemporaryDirectory() as folder:
        (Path(folder) / "config.toml").write_text(config)
        env = os.environ | {"WORKSHOP_CONFIG": f"{folder}/config.toml", "XDG_STATE_HOME": folder, "PYTHONPATH": str(PLUGIN)}
        event = {"tool_name": "Bash", "tool_input": {"command": command, **(inputs or {})}, **fields} | ({} if cwd is None else {"cwd": cwd})
        done = subprocess.run(["python3", "-m", "workshop", "acting-guard", *args], input=json.dumps(event), env=env, cwd=PLUGIN, capture_output=True, text=True)
    assert not done.stdout, done.stdout  # it never prints a decision
    return done.returncode, done.stderr


def given(said: str) -> list[str]:
    return [line.strip() for line in said.splitlines() if " -> " in line]


def said(command: str, cwd: object = "/start") -> str:
    from workshop import short_paths  # here, so the hook tests run against a tree without it

    return short_paths.message({"tool_input": {"command": command}, "cwd": cwd})


def resent(command: str, paths: list[str]) -> str:
    """The call with the paths of the message put in as whole words, in order where a word comes twice."""
    fulls: dict[str, list[str]] = {}
    for raw, full in (line.split(" -> ") for line in paths):
        fulls.setdefault(raw, []).append(full)
    for raw, each in fulls.items():
        command = re.sub(rf"(?<![^\s>]){re.escape(raw)}(?![^\s;)])", lambda _, each=each: each.pop(0) if each[1:] else each[0], command)
    return command


class Hook(unittest.TestCase):
    def test_a_short_path_after_a_cd_is_stopped_with_its_full_path(self):
        for command, paths in STOPPED.items():
            with self.subTest(command=command):
                code, message = guard(command)
                self.assertEqual((code, given(message)), (2, paths))
                self.assertIn("no denial", message)
                self.assertFalse(message.startswith("Refused: "))
                worded = f"PreToolUse:Bash hook error: [workshop acting-guard lead || exit 2]: {message}"
                self.assertEqual([kind for kind, wording in transcripts.DENIALS.items() if wording.match(worded)], [])

    def test_the_call_with_those_paths_passes(self):
        for command, paths in STOPPED.items():
            again = resent(command, paths)
            with self.subTest(command=again):
                self.assertEqual(guard(again), (0, ""))

    def test_other_calls_pass_with_no_output(self):
        for command in PASSED:
            with self.subTest(command=command):
                self.assertEqual(guard(command), (0, ""))

    def test_an_event_with_no_usable_cwd(self):
        for cwd in (None, 7, ["x"], "rel"):
            with self.subTest(cwd=cwd):
                self.assertEqual(given(guard("cd /w && rm f", cwd)[1]), ["f -> /w/f"])
                self.assertEqual(guard("cd sub && rm f", cwd), (0, ""))

    def test_a_label_refusal_comes_first_with_its_own_words(self):
        code, message = guard("cd /w && rm f && gh label edit ai")
        self.assertEqual(code, 2)
        self.assertTrue(message.startswith("Refused: "), message)
        self.assertNotIn("/w/f", message)

    def test_a_short_folder_is_in_doubt_where_the_session_has_a_cdpath(self):
        with mock.patch.dict(os.environ, {"CDPATH": "/x"}):
            self.assertEqual(said("cd sub && rm f"), "")
            self.assertEqual(given(said("cd /w && rm f")), ["f -> /w/f"])

    def test_the_brief_and_the_page_say_so(self):
        for work_items in ("", "[ai]"):
            self.assertIn("A hook stops a Bash call with a short path after a `cd`. Send the same call again with the full paths it gives.", section(principal_brief(work_items), "How to help", "##"))
        self.assertIn("short path after a `cd`", section(DOCS.read_text(encoding="utf-8"), "Talk to the Principal", "###"))


def call(rng: random.Random, root: str) -> tuple[str, str]:
    """A call, and a twin that prints the folder at each path."""
    real, twin = [], []
    for at in range(rng.randint(2, 7)):
        kind = rng.choice(["cd", "cd", "rm", "redirect", "open", "close", "chain"])
        name = f"{rng.choice(['', '../', './'])}n{at}"
        if kind == "cd":
            line = rng.choice([f"cd {root}/a", "cd ..", "cd b", f"V{at}={root}; cd $V{at}/a", "cd 'd e'"])
            line = (line, f"{line} 2>/dev/null")[rng.random() < 0.2]
            real.append(line)
            twin.append(line)
        elif kind in ("rm", "redirect"):
            real.append(f"rm {name}" if kind == "rm" else f"echo > {name}")
            twin.append(f'echo "{name}=$PWD/{name.removeprefix("./")}"')
        elif kind == "chain":
            line = rng.choice(["false && cd {r}/a || {p}", "cd {r}/a && {p} || true", "true && cd {r}/a || true && {p}", "cd {r}/a || true; {p}", "false && cd {r}/a || {{ true; {p}; }}", "cd {r}/a || {{ true; {p}; }}", "false && cd {r}/a || ({p})", "true && cd {r}/a; {p}"])
            real.append(line.format(r=root, p=f"rm {name}"))
            twin.append(line.format(r=root, p=f'echo "{name}=$PWD/{name.removeprefix("./")}"'))
        elif kind == "open" or real.count("(") > real.count(")"):
            bracket = "(" if kind == "open" else ")"
            real.append(bracket)
            twin.append(bracket)
    ends = [")"] * (real.count("(") - real.count(")"))
    return joined([*real, *ends]), joined([*twin, *ends])


def joined(lines: list[str]) -> str:
    return "; ".join(["cd .", *lines]).replace("(;", "(").replace("; )", ")").replace("()", "(true)")


class Rules(unittest.TestCase):
    def test_each_path_is_the_one_the_shell_would_use_and_the_call_then_passes(self):
        rng = random.Random(1363)
        with tempfile.TemporaryDirectory() as made:
            root = os.path.realpath(made)
            for folder in ("a/b", "d e", "a/d e"):
                Path(root, folder).mkdir(parents=True, exist_ok=True)
            checked = 0
            while checked < 150:
                real, twin = call(rng, root)
                shell = subprocess.run(["bash", "-e", "-c", twin], cwd=root, capture_output=True, text=True)
                if shell.returncode:  # a `cd` to a folder that isn't there
                    continue
                checked += 1
                used = dict(line.split("=", 1) for line in shell.stdout.splitlines())
                paths = given(said(real, root))
                named = {raw: shlex.split(full)[0] for raw, full in (line.split(" -> ") for line in paths)}
                with self.subTest(call=real):
                    if "&&" in real or "||" in real:  # the check can let such a path through, but never gives a wrong one
                        self.assertLessEqual(named.items(), used.items())
                    else:
                        self.assertEqual(named, used)
                    self.assertTrue(all(full.startswith("/") for full in named.values()))
                    self.assertEqual(said(resent(real, paths), root), "")


if __name__ == "__main__":
    unittest.main()
