"""The hooks of an agent, run as Claude Code runs them, with no `~/.local/bin` on PATH."""

import isolation  # noqa: F401
import json
import subprocess
import tempfile
import unittest
from pathlib import Path

from workshop.tools import agent_settings, with_guard, with_session_hook, with_token
from workshop.transcripts import DENIALS

BIN = Path(__file__).resolve().parents[1] / "bin/workshop"
TOKEN = "gh" + "p_" + "a1B2" * 9


class OffPath(unittest.TestCase):
    def setUp(self):
        self.home = Path(tempfile.mkdtemp()) / "a home"
        self.link = self.home / ".local/bin/workshop"
        self.link.parent.mkdir(parents=True)
        self.link.symlink_to(BIN)
        self.flag = self.home / "flag.json"
        settings = with_guard(with_session_hook(with_token(agent_settings(base="main"), {"GH_TOKEN": "x"}), True), self.flag)
        self.flag.write_text(json.dumps(settings))
        self.hooks = settings["hooks"]

    def run_hooks(self, event, **said):
        """Each hook on that event, with its exit code, what it printed and what it said."""
        env = {"HOME": str(self.home), "PATH": "/usr/bin:/bin", "WORKSHOP_CONFIG": str(self.home / "none.toml")}
        stdin = json.dumps({"hook_event_name": event, "session_id": "s-1", "tool_name": "Bash", "cwd": "/", **said})
        commands = [hook["command"] for group in self.hooks[event] for hook in group["hooks"]]
        return [(command, subprocess.run(["/bin/sh", "-c", command], input=stdin, env=env, capture_output=True, text=True)) for command in commands]

    def test_both_guards_run_and_the_one_on_spacing_refuses(self):
        local, spacing = self.run_hooks("PreToolUse", tool_input={"command": "gh  pr  merge 5"})
        self.assertEqual((local[1].returncode, local[1].stderr), (0, ""))
        self.assertEqual(spacing[1].returncode, 2)
        self.assertRegex(f"PreToolUse:Bash hook error: [{spacing[0]}]: {spacing[1].stderr}", DENIALS["guard"])
        for command, done in self.run_hooks("PreToolUse", tool_input={"command": "ls"}):
            self.assertEqual((done.returncode, done.stderr), (0, ""), command)

    def test_a_token_is_hidden_and_the_session_hook_runs(self):
        ((_, hidden),) = self.run_hooks("PostToolUse", tool_response={"stdout": TOKEN})
        self.assertEqual(hidden.returncode, 0, hidden.stderr)
        self.assertIn("<hidden secret>", hidden.stdout)
        self.assertNotIn(TOKEN, hidden.stdout)
        for command, done in self.run_hooks("SessionStart"):
            self.assertEqual(done.returncode, 0, f"{command}: {done.stderr}")

    def test_with_no_link_each_guard_stops_the_call(self):
        self.link.unlink()
        found = self.run_hooks("PreToolUse", tool_input={"command": "ls"})
        self.assertEqual([done.returncode for _, done in found], [2, 2])


if __name__ == "__main__":
    unittest.main()
