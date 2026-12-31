"""What `workshop doctor` says a run needs, and what it can go without."""

import isolation  # noqa: F401
import contextlib
import io
import json
import os
import shlex
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from workshop import __main__ as cli
from workshop import doctor, updates

NEEDED = {"herdr": "herdr 99.0.0", "wt": "wt v99.0.0", "gh": "gh version 99.0.0", "git": "git version 99.0.0", "claude": "99.0.0"}
EXTRA = {"tool hunk": "reviews cannot open", "scanner gitleaks": "security skips it", "scanner zizmor": "security skips it", "scanner ruff": "security skips it", "plannotator": "can't comment", "tick timer": "only when you run", "review scripts": "threads", "worktrunk hook": "old copy of the base"}
NO_PLUGIN = json.dumps({"result": {"plugins": []}})


class Machine(unittest.TestCase):
    """A home and a PATH with only what a test puts there."""

    def setUp(self):
        self.home = Path(tempfile.mkdtemp())
        self.bin = self.home / "bin"
        self.bin.mkdir()
        for tool, said in NEEDED.items():
            self.stub(tool, f"echo '{said}'")
        self.herdr(NO_PLUGIN)
        self.timer("LoadState=not-found\nUnitFileState=")
        self.link = self.home / ".local/bin/workshop"
        self.link.parent.mkdir(parents=True)
        self.link.symlink_to(updates.CHECKOUT / "plugins/workshop/bin/workshop")
        self.example = {"HOME": str(self.home), "PATH": str(self.bin), "XDG_CONFIG_HOME": str(self.home / ".config"), "TMPDIR": tempfile.gettempdir()}
        for patcher in (mock.patch.dict(os.environ, self.example), mock.patch.object(updates, "LINK", self.link)):
            patcher.start()
            self.addCleanup(patcher.stop)

    def stub(self, tool, script):
        (self.bin / tool).write_text(f"#!/bin/sh\n{script}\n")
        (self.bin / tool).chmod(0o755)

    def herdr(self, plugins):
        self.stub("herdr", f"[ \"$1\" = plugin ] || {{ echo 'herdr 99.0.0'; exit; }}\necho '{plugins}'")

    def timer(self, state):
        self.stub("systemctl", f"echo '{state}'")

    def doctor(self, *args):
        """The lines and the exit code."""
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = cli.dispatch(["doctor", *args])
        return out.getvalue().splitlines(), code

    def line(self, name):
        (found,) = [line for line in self.doctor("--no-launch")[0] if line[5:].startswith(f"{name}:")]
        return found


class Needed(Machine):
    def test_each_missing_required_tool_fails_and_says_it_is_required(self):
        for tool in NEEDED:
            with self.subTest(tool):
                kept = (self.bin / tool).rename(self.home / tool)
                self.assertEqual(self.line(f"tool {tool}"), f"FAIL tool {tool}: required: not on PATH")
                with contextlib.redirect_stdout(io.StringIO()), mock.patch.object(cli, "doctor", lambda *a: list(doctor.machine())):
                    self.assertEqual(cli.show_doctor({}, False, False), 1)
                kept.rename(self.bin / tool)
                self.assertTrue(self.line(f"tool {tool}").startswith(f"ok   tool {tool}: passed: required"))

    def test_doctor_with_a_repo_ends_with_a_report_whichever_required_tool_is_missing(self):
        repo = self.home / "repo"
        (repo / ".git").mkdir(parents=True)
        config = self.home / ".config/workshop/config.toml"
        config.parent.mkdir(parents=True)
        config.write_text(f'[repos.demo]\npath = "{repo}"\nsource = "github"\n')
        for tool in NEEDED:
            for args in (["--no-launch"], []):
                with self.subTest(tool, args=args), mock.patch.dict(os.environ, {"XDG_STATE_HOME": str(self.home / ".local/state")}), mock.patch.object(doctor, "unresolved", return_value=[]):
                    kept = (self.bin / tool).rename(self.home / tool)
                    try:
                        lines, code = self.doctor(*args)
                    finally:
                        kept.rename(self.bin / tool)
                    self.assertIn(f"FAIL tool {tool}: required: not on PATH", lines)
                    self.assertEqual(code, 1)
                    self.assertEqual("skip demo git checks: skipped: git is not on PATH" in lines, tool == "git")

    def test_the_real_command_reports_whichever_required_tool_is_missing(self):
        for name in ("bash", "dirname", "readlink"):  # what the command itself starts with, as /usr/bin has a git
            (self.bin / name).symlink_to(f"/usr/bin/{name}")
        (self.home / "repo/.git").mkdir(parents=True)
        config = self.home / ".config/workshop/config.toml"
        config.parent.mkdir(parents=True)
        for text in ("", f'[repos.demo]\npath = "{self.home / "repo"}"\nsource = "github"\n'):
            if text:
                config.write_text(text)
            for tool in NEEDED:
                with self.subTest(tool, config=bool(text)):
                    kept = (self.bin / tool).rename(self.home / tool)
                    try:
                        done = subprocess.run([self.link, "doctor", "--no-launch"], capture_output=True, text=True, env=self.example)
                    finally:
                        kept.rename(self.bin / tool)
                    self.assertIn(f"FAIL tool {tool}: required: not on PATH", done.stdout.splitlines(), done.stderr)
                    self.assertEqual((done.returncode, done.stderr), (1, ""))

    def test_a_command_that_is_missing_or_points_at_nothing_fails(self):
        for target in (None, self.home / "gone"):
            with self.subTest(target):
                self.link.unlink(missing_ok=True)
                if target:
                    self.link.symlink_to(target)
                line = self.line("tool workshop")
                self.assertTrue(line.startswith("FAIL tool workshop: required: "))
                self.assertIn(doctor.PLUGIN_INSTALL, line)


class Extra(Machine):
    def test_each_missing_optional_part_passes_and_says_what_it_costs(self):
        for name, cost in EXTRA.items():
            with self.subTest(name):
                line = self.line(name)
                self.assertTrue(line.startswith(f"ok   {name}: passed: optional: "), line)
                self.assertIn(cost, line)

    def test_doctor_exits_0_with_each_required_check_passing_and_each_optional_part_missing(self):
        runs = self.home / ".local/state/workshop/runs"
        (self.home / ".claude.json").write_text(json.dumps({"projects": {str(runs): {"hasTrustDialogAccepted": True}}}))
        config = self.home / ".config/workshop/config.toml"
        config.parent.mkdir(parents=True)
        config.write_text("[repos]\n")
        with mock.patch.dict(os.environ, {"XDG_STATE_HOME": str(self.home / ".local/state")}), mock.patch.object(doctor, "unresolved", return_value=[]), mock.patch.object(updates, "missing", return_value=[]):
            lines, code = self.doctor("--no-launch")
        self.assertEqual(([line for line in lines if line.startswith("FAIL")], code), ([], 0))
        self.assertEqual({name for name in EXTRA if any(line.startswith(f"ok   {name}: passed: optional: ") for line in lines)}, set(EXTRA))

    def test_each_part_that_is_there_has_nothing_to_say(self):
        root = self.home / "annotate"
        for path in (root / "bin/plannotator-tui.exe", *(self.home / ".config/herdr/bin" / name for name in ("hunk-pr-notes", "hunk-pr-push")), self.home / ".config/worktrunk/hooks/sync-default-branch"):
            path.parent.mkdir(parents=True, exist_ok=True)
            path.touch()
        (self.home / ".config/worktrunk/config.toml").write_text((updates.CHECKOUT / "worktrunk/config.toml").read_text())
        self.herdr(json.dumps({"result": {"plugins": [{"plugin_root": str(root)}]}}))
        self.timer("LoadState=loaded\nUnitFileState=enabled")
        for name in ("plannotator", "tick timer", "review scripts", "worktrunk hook"):
            with self.subTest(name):
                self.assertEqual(self.line(name), f"ok   {name}: passed: optional")

    def test_a_timer_that_is_there_and_off_is_called_off(self):
        self.timer("LoadState=loaded\nUnitFileState=disabled")
        line = self.line("tick timer")
        self.assertIn("is off", line)
        self.assertNotIn("not installed", line)

    def test_a_check_that_cannot_run_cannot_tell_and_passes(self):
        def no_systemctl():
            (self.bin / "systemctl").unlink()

        faults = {
            "no systemctl": ("tick timer", no_systemctl),
            "no user session": ("tick timer", lambda: self.stub("systemctl", "echo 'Failed to connect to bus' >&2; exit 1")),
            "herdr fails": ("plannotator", lambda: self.stub("herdr", "exit 1")),
            "herdr says nothing": ("plannotator", lambda: self.stub("herdr", "exit 0")),
            "herdr says something else": ("plannotator", lambda: self.stub("herdr", "echo '[]'")),
            "no herdr": ("plannotator", lambda: (self.bin / "herdr").unlink()),
            "a broken worktrunk config": ("worktrunk hook", self.broken_worktrunk),
        }
        for why, (name, fault) in faults.items():
            with self.subTest(why):
                fault()
                line = self.line(name)
                self.assertTrue(line.startswith(f"ok   {name}: passed: optional: can't tell"), line)

    def broken_worktrunk(self):
        config = self.home / ".config/worktrunk/config.toml"
        config.parent.mkdir(parents=True)
        config.write_text("not toml")

    def test_a_herdr_that_never_answers_is_given_up_on(self):
        self.stub("herdr", "exec /usr/bin/sleep 30")
        with mock.patch.object(doctor, "VERSION_SECONDS", 0.2):
            self.assertIn("can't tell", self.line("plannotator"))


class FirstSteps(Machine):
    def test_with_no_config_it_checks_the_tools_then_says_what_to_copy_where(self):
        lines, code = self.doctor("--no-launch")
        self.assertEqual((code, [line for line in lines if line.startswith("FAIL")]), (1, lines[-1:]))
        self.assertIn("ok   tool git: passed: required", lines)
        example, config = updates.CHECKOUT / "plugins/workshop/config.example.toml", self.home / ".config/workshop/config.toml"
        self.assertIn(str(example), lines[-1])
        subprocess.run(["/bin/sh", "-c", lines[-1].partition("add your repos: ")[2]], check=True, env={"PATH": "/usr/bin:/bin"})
        self.assertEqual((config.read_text(), config.stat().st_mode & 0o777), (example.read_text(), 0o600))

    def test_the_trust_command_works_before_the_run_folder_exists(self):
        self.stub("claude", "pwd")
        runs = self.home / "my state/workshop/runs"
        said = doctor.run_folder(runs).detail.partition("stops the run. ")[2].partition(", accept")[0]
        done = subprocess.run(["/bin/sh", "-c", said], check=True, capture_output=True, text=True, env={"PATH": f"{self.bin}:/usr/bin:/bin"})
        self.assertEqual(done.stdout.strip(), str(runs))
        self.assertIn(shlex.quote(str(runs)), said)


if __name__ == "__main__":
    unittest.main()
