"""The hook on a command that prints every variable of the environment."""

import isolation  # noqa: F401
import contextlib
import io
import json
import random
import shlex
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from workshop import env_dump, session_token, spacing, transcripts  # noqa: E402

DUMPS = ["env", "env | grep TOKEN", "env A=1", "env -u HOME", "env -0", "env --unset HOME", "printenv", "printenv -0", "export", "export -p", "declare -p", "declare", "declare -x", "typeset -p", "set", "cat /proc/1/environ", "cat /proc/self/environ", "tr '\\0' '\\n' < /proc/123/environ", "strings \"/proc/$$/environ\"", "grep TOKEN /proc/self/environ", "xargs -0 -a /proc/1/environ", "cat /proc/$(pgrep -f x)/environ"]
RUNS = [
    "env NAME=value command", "env -u NAME command", "env -i A=1", "env -i", "env --help", "env FOO=1 python3 x.py", "printenv NAME", "echo \"$NAME\"", "declare -p NAME", "declare -f", "export NAME=value", "export -p NAME", "set -e", "set -- a b", "set -o pipefail", "command -v env", "which env", "man set",
    "echo 'env'", "echo \"set\"", "cat <<EOF\nenv\nset\nEOF\n", "git commit -m 'stop env and set'", "git commit -m \"$(cat <<'EOF'\nfix env\nexport\nEOF\n)\"", "grep env file", "grep -n set tools.py", "cat .env", "cp .env /tmp/x", "ls env/", "grep -r /proc/self/environ docs", "git log --grep /proc/1/environ", "echo /proc/1/environ", "ls -l /proc/1/environ", "git remote set-url origin x", "bash -c 'echo $HOME'", "sudo env A=1 make", "timeout 5 printenv HOME", "echo hi # env",
]
UNREADABLE = "echo $(( env[ \n env"


class Hook(unittest.TestCase):
    def guard(self, command, tool="Bash"):
        """The exit code and the words of the hook that every session workshop starts has."""
        flag = Path(tempfile.mkdtemp()) / "settings.json"
        flag.write_text("{}", encoding="utf-8")
        event = json.dumps({"tool_name": tool, "tool_input": {"command": command}})
        said = io.StringIO()
        with mock.patch("sys.stdin", io.StringIO(event)), contextlib.redirect_stderr(said):
            code = spacing.main(str(flag))
        return code, said.getvalue().strip()

    def test_a_command_that_prints_every_variable_is_stopped(self):
        for command in DUMPS:
            with self.subTest(command=command):
                self.assertEqual(self.guard(command), (2, env_dump.MESSAGE))

    def test_a_command_that_prints_one_or_none_runs(self):
        for command in RUNS:
            with self.subTest(command=command):
                self.assertEqual(self.guard(command), (0, ""))

    def test_it_is_stopped_however_it_is_wrapped(self):
        wraps = [
            lambda c: f"sudo {c}", lambda c: f"sudo -u root {c}", lambda c: f"timeout 5 {c}", lambda c: f"A=1 {c}",
            lambda c: f"bash -c {shlex.quote(c)}", lambda c: f"sh -lc {shlex.quote(c)}", lambda c: f"echo $( {c} )", lambda c: f"echo `{c}`",
            lambda c: f"cd /tmp && {c}", lambda c: f"true; {c}; true", lambda c: f"{c} > out.txt", lambda c: f"{c} >>out.txt 2>&1", lambda c: f"{c} 2>&1 | head",
            lambda c: f"if true; then {c}; fi", lambda c: f"({c})",
        ]
        chosen = random.Random(1736)
        plain = ["env", "env A=1", "printenv", "export", "export -p", "declare -p", "typeset -p", "set", "cat /proc/1/environ"]
        for _ in range(400):
            command = chosen.choice(plain)
            if not command.startswith(("export", "declare", "typeset", "set")) and chosen.random() < 0.5:
                command = f"/usr/bin/{command}"
            for wrap in chosen.sample(wraps, chosen.randint(1, 2)):
                if "`" not in command or wrap("x") != "echo `x`":
                    command = wrap(command)
            with self.subTest(command=command):
                self.assertEqual(env_dump.message(command), env_dump.MESSAGE)

    def test_a_command_it_cannot_read_is_stopped_only_where_it_names_one(self):
        with self.assertRaises(ValueError):
            spacing.split(UNREADABLE)
        self.assertEqual(self.guard(UNREADABLE), (2, env_dump.UNREAD))
        self.assertEqual(self.guard("echo 'no end .env environment"), (0, ""))
        self.assertEqual(self.guard("echo 'no end of set"), (2, env_dump.UNREAD))

    def test_only_bash_is_looked_at(self):
        self.assertEqual(self.guard("env", tool="Read"), (0, ""))

    def test_a_command_with_no_such_word_is_not_taken_apart(self):
        with mock.patch.object(spacing, "split") as split:
            self.assertEqual(env_dump.message("git status && ls settings offset reset"), "")
        split.assert_not_called()

    def test_the_run_logs_no_denied_call(self):
        for words in (env_dump.MESSAGE, env_dump.UNREAD):
            said = f"PreToolUse:Bash hook error: [{transcripts.GUARD_HOOK} /x.json || exit 2]: {words}"
            self.assertFalse(transcripts.DENIALS["guard"].match(said), words)
            self.assertIn("printenv NAME", words)
            self.assertTrue(words.startswith("Not run yet, and this is no denial"), words)


class Resumed(unittest.TestCase):
    """A resume has only the hook in the local settings."""

    def guard(self, role):
        root, work = Path(tempfile.mkdtemp()), Path(tempfile.mkdtemp())
        record = root / "agent-settings" / "sessions" / "abc.guard"
        record.parent.mkdir(parents=True)
        if role:
            record.write_text(json.dumps({"role": role, "grant": []}), encoding="utf-8")
        event = json.dumps({"session_id": "abc", "cwd": str(work), "tool_name": "Bash", "tool_input": {"command": "env | grep X"}})
        said = io.StringIO()
        with mock.patch("sys.stdin", io.StringIO(event)), mock.patch.dict("os.environ", {"CLAUDE_PROJECT_DIR": str(work)}), contextlib.redirect_stderr(said):
            return session_token.guard_main(root)

    def test_a_run_agent_keeps_the_hook_and_your_own_session_has_none(self):
        self.assertEqual((self.guard("run"), self.guard("")), (2, 0))


if __name__ == "__main__":
    unittest.main()
