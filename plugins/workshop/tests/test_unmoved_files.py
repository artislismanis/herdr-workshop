"""Saved files with old names: `workshop doctor` names them, and nothing is written among them. docs/reference/run-files.md, Old names in the saved files."""

import isolation  # noqa: F401
import contextlib
import io
import json
import os
import random
import subprocess
import tempfile
import unittest
from dataclasses import fields
from functools import partial
from pathlib import Path
from types import UnionType
from typing import Any, get_args, get_origin
from unittest import mock

from board_fakes import run as made
from workshop import old_names, updates
from workshop.__main__ import main
from workshop.doctor import saved_files
from workshop.features import principal_wait
from workshop.gh_login import MADE_UP, NEW_SESSION, NO_LOGIN, agent_env, record_new
from workshop.store import FORMAT, Run, Store, UnknownFormat
from workshop.tools import Tools

NEW_FILES = ("merged-prs.json", "operator-proposals.json", "principal-cost.json", "wait-principal.json")


class Folder(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.home = Path(folder.name)
        self.root = self.home / "state" / "workshop"
        self.config = self.home / "config.toml"
        self.config.write_text("[repos]\n", encoding="utf-8")
        env = mock.patch.dict(os.environ, {"WORKSHOP_CONFIG": str(self.config), "XDG_STATE_HOME": str(self.home / "state")})
        env.start()
        self.addCleanup(env.stop)

    def put(self, name, text="{}"):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text if isinstance(text, str) else json.dumps(text), encoding="utf-8")
        return path

    def tree(self):
        """Each file and folder, the lock and the queue for it too."""
        return {str(path.relative_to(self.home)): path.read_bytes() if path.is_file() else None for path in self.home.rglob("*")}

    def looked(self):
        """What the doctor says of the saved files. It leaves the folder as it is."""
        before = self.tree()
        (found,) = saved_files(self.root)
        self.assertEqual(self.tree(), before)
        return found

    def main(self, *argv, stdin=""):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err), mock.patch("sys.stdin", io.StringIO(stdin)):
            code = main(list(argv))
        return code, out.getvalue(), err.getvalue()


class Doctor(Folder):
    def test_a_fresh_install_passes_and_stays_as_it_was(self):
        for make in (lambda: None, lambda: self.root.mkdir(parents=True), lambda: (self.root / "runs").mkdir()):
            make()
            found = self.looked()
            self.assertEqual((found.ok, found.detail, found.note), (True, "", ""))

    def test_the_checks_that_start_an_agent_leave_a_fresh_install_as_it_was(self):
        """The whole command, with a real call to a stand-in for `claude`. A folder that was there, or that a run uses, stays."""
        def checks(*_):
            Tools("agent-token", "read-token").claude("hi", "opus", [])
            return []

        self.root.parent.mkdir()  # `~/.local/state`, which is not workshop's own
        (self.home / "bin").mkdir()
        claude =self.home / "bin" / "claude"
        claude.write_text("""#!/bin/sh\ncat >/dev/null\necho '{"type": "result", "result": "ready", "is_error": false, "total_cost_usd": 0, "usage": {}, "modelUsage": {}}'\n""", encoding="utf-8")
        claude.chmod(0o755)
        with mock.patch.dict(os.environ, {"PATH": f"{claude.parent}:{os.environ['PATH']}"}), mock.patch("workshop.__main__.doctor", side_effect=checks) as ran:
            for make in (lambda: None, lambda: (self.root / "runs").mkdir(parents=True), lambda: self.put("agent-settings/sessions/s-1", "read"), lambda: (self.root / NO_LOGIN).mkdir()):
                make()
                before = self.tree()
                self.assertEqual(self.main("doctor"), (0, "", ""))
                self.assertEqual(self.tree(), before)
            self.assertEqual(ran.call_count, 4)

    def test_files_of_this_version_pass(self):
        store = Store(self.root)
        store.save(made())
        store.write("merged-prs.json", {})
        store.note("r", "1", "check_failed", reason="x")
        self.assertTrue(self.looked().ok)

    def test_each_old_name_fails_with_its_path_and_one_command(self):
        cases = {
            "runs/r--1.json": ({"repo": "r", "key": "1"}, "format 1"),
            "runs/r--2.json": ({"format": 2, "repo": "r"}, "format 2"),
            "runs/r--3.json": ('{\n  "format": 2,\n  "reason": "' + "x" * 400, "format 2"),  # it won't load, and the number is still read
            **{name: ({}, "this name is old") for name in old_names.saved("state_files")},
            "lead/CLAUDE.md": ("", f"{self.root / 'lead'}: this name is old"),
            "runs/r--1/ticket.json": ({}, "this name is old"),
            "runs/r--1/lead.json": ({}, "this name is old"),
            "agent-settings/goes/ticket-abc.json": ({}, "this name is old"),
            "events.jsonl": ('{"type": "step"}\n{"type": "landed"}\n', "events.jsonl:2: the event `landed` has an old name"),
        }
        for name, (content, said) in cases.items():
            with self.subTest(name):
                path = self.put(name, content)
                found = self.looked()
                self.assertFalse(found.ok)
                self.assertIn(said, found.detail)
                self.assertIn(str(self.root / name.split("/")[0]), found.detail)
                self.assertEqual(found.detail.count("run: "), 1)
                self.assertIn("scripts/move_state.py --checkout", found.detail)
                path.unlink()
                if name.startswith("lead/"):
                    path.parent.rmdir()
        self.assertTrue(self.looked().ok)

    def test_a_move_or_an_undo_that_was_cut_off_fails(self):
        cut = self.root / "before-move-2"
        self.put("before-move-1/list.json")
        self.put("before-move-2/list.json")
        self.put("moved.json", {"at": "x", "backup": "before-move-1", "format": 2})  # the move before this one ended
        self.assertTrue(self.looked().detail.startswith(f"{cut}: a move was cut off."))
        self.put("moved.json", {"at": "x", "backup": cut.name, "format": FORMAT})
        self.assertTrue(self.looked().ok)
        undo = self.put("undo.json", {"backup": cut.name})
        found = self.looked()
        self.assertFalse(found.ok)
        self.assertTrue(found.detail.startswith(f"{undo}: an undo of the move was cut off."))

    def test_a_file_it_cant_read_fails_and_the_ones_after_it_are_still_looked_at(self):
        bad = [self.put(name, text) for name, text in (("runs/a--1.json", ""), ("runs/b--1.json", '{"format": 3, "rep'), ("runs/c--1.json", "[]"), ("sizes.json", "{"), ("workstreams/w/record.json", ""))]
        closed = self.put("runs/d--1.json", {"format": 3})
        old = self.put("runs/e--1.json", {"format": 2})
        with mock.patch.object(Path, "read_bytes", autospec=True, side_effect=lambda path, real=Path.read_bytes: self.shut(path, closed, real)):
            (found,) = saved_files(self.root)
        self.assertFalse(found.ok)
        for path in (*bad, closed):
            self.assertIn(f"{path}: can't be read", found.detail)
        self.assertIn(f"{old}: it has the old format 2", found.detail)

    def shut(self, path, closed, real):
        if path == closed:
            raise PermissionError(13, "Permission denied")
        return real(path)

    def test_a_plugin_with_no_tables_checks_the_format_and_says_so(self):
        self.put("runs/r--1.json", {"format": FORMAT, "repo": "r", "key": "1", "repo_path": "/r", "base": "main", "pipeline": {}})
        with mock.patch.object(old_names, "TABLES", self.home / "none"):
            found = self.looked()
            self.assertTrue(found.ok)
            self.assertIn("only the format was checked", found.note)
            self.put("runs/r--2.json", {"format": 2})
            self.assertIn("old format 2", self.looked().detail)

    def test_the_command_runs_the_doctor_with_a_bad_config_too(self):
        self.put("runs/r--1.json", {"format": 2})
        self.config.write_text('[lead]\nact = ["tickets"]\n', encoding="utf-8")
        before = self.tree()
        code, out, err = self.main("doctor", "--no-launch")
        self.assertEqual((code, self.tree()), (1, before))
        self.assertIn("`lead.act` to `operator.act`", err)
        self.assertIn("it has the old format 2", out)


class NoWrites(Folder):
    """An install can end minutes before it goes back. What starts in between leaves the old files alone."""

    def old_states(self):
        for name, content in (("runs/r--1.json", {"repo": "r", "key": "1"}), ("runs/r--1.json", {"format": 2, "repo": "r", "key": "1"}), ("lead-cost.json", {}), ("lead/CLAUDE.md", ""), ("before-move-1/list.json", {}), ("undo.json", {"backup": "before-move-1"})):
            with self.subTest(name, content=content):
                path = self.put(name, content)
                yield
                path.unlink()
                if name.startswith(("lead/", "before-move-1/")):
                    path.parent.rmdir()

    def test_the_store_refuses_each_write(self):
        for _ in self.old_states():
            before, store = self.tree(), Store(self.root)
            for write in (lambda: store.save(made("2")), lambda: store.write("sizes.json", {}), lambda: store.event(made("2"), "answered", answer="x"), lambda: store.note("r", "2", "check_failed", reason="x")):
                with self.assertRaisesRegex(UnknownFormat, "move_state.py"):
                    write()
            self.assertEqual(self.tree(), before)

    def test_no_command_and_no_hook_writes(self):
        said = json.dumps({"session_id": "s-1", "hook_event_name": "SessionStart", "source": "startup", "cwd": str(self.home), "tool_name": "Bash", "tool_input": {"command": "true"}})
        commands = (("status",), ("needs-you",), ("lead",), ("wait",), ("board",), ("sample",), ("advance",), ("focus",), ("tick",), ("start", "r", "1"), ("workstream", "r/1", "open"))
        for _ in self.old_states():
            before = self.tree()
            with mock.patch.object(updates, "CHECKOUT", self.home):
                for argv in commands:
                    code, _, err = self.main(*argv)
                    self.assertEqual(code, 1, argv)
                    self.assertIn("move_state.py", err)
                for argv in (("session-token",), ("label-check",), ("acting-guard",), ("acting-guard", "lead")):
                    self.main(*argv, stdin=said)
                record_new("s-2", "lead")
            self.assertEqual(self.tree(), before)

    def test_the_hook_of_an_agent_with_a_token_makes_no_folder(self):
        said = json.dumps({"session_id": "s-1", "hook_event_name": "SessionStart", "source": "startup", "cwd": str(self.home)})
        for _ in self.old_states():
            before = self.tree()
            for kind in ("read", "lead"):
                env = {"GH_TOKEN": MADE_UP, "GH_CONFIG_DIR": str(self.root / NO_LOGIN), NEW_SESSION: kind, "CLAUDE_ENV_FILE": str(self.home / "none" / "env")}
                with mock.patch.dict(os.environ, env):
                    self.main("session-token", stdin=said)
                    self.assertEqual(agent_env()["GH_CONFIG_DIR"], str(self.root / NO_LOGIN))
            self.assertEqual(self.tree(), before)

    def test_a_wait_that_gets_past_the_command_writes_nothing(self):
        self.put("runs/r--1.json", {"format": 2, "repo": "r", "key": "1"})
        before = self.tree()
        with self.assertRaises(UnknownFormat):
            principal_wait.wait(mock.Mock(store=Store(self.root), clock=lambda: 1.8e9), {}, "", "wait-principal.json")
        self.assertEqual(self.tree(), before)


class NamesOnDisk(Folder):
    """The files hold the names of the code."""

    def test_a_run_has_the_names_of_its_fields(self):
        store = Store(self.root)
        store.save(made(sender="qa", sender_who="principal", your_reviewed=True, left_as="x", work_item_changed=True))
        found = json.loads(store.path("r", "1").read_text(encoding="utf-8"))
        known = {one.name for one in fields(Run)}
        self.assertEqual({key for key in found if key not in known}, {"format"} | {key for key in made().saved() if key not in known})
        self.assertEqual((found["format"], found["sender"], found["sender_who"], found["your_reviewed"]), (FORMAT, "qa", "principal", True))

    def test_an_event_has_its_own_type(self):
        store = Store(self.root)
        run = made()
        store.event(run, "ended", state="merged", source="work_item")
        store.note("r", "1", "went_on", step="build", reason="x")
        lines = [json.loads(line) for line in (self.root / "events.jsonl").read_text(encoding="utf-8").splitlines()]
        self.assertEqual([one["type"] for one in lines], ["ended", "went_on"])
        self.assertEqual(lines[0]["source"], "work_item")

    def test_each_state_file_has_its_name_and_its_keys(self):
        store = Store(self.root)
        held = {"work_items": [{"work_item": "r/1", "stop_count": 1}], "layer": "x"}
        for name in (*NEW_FILES, *old_names.saved("state_files").values(), "sizes.json", "rate.json", "protected-files.json", "follow-ups.json", "workstreams/w/record.json", "workstreams/reconcile.json", "runs/r--1/operator.json", "runs/r--1/work-item.json", "runs/r--1/findings.json"):
            with self.subTest(name):
                (self.root / name).parent.mkdir(parents=True, exist_ok=True)
                store.write(name, held)
                self.assertEqual(json.loads((self.root / name).read_text(encoding="utf-8")), held)
        self.assertTrue(self.looked().ok)

    def test_a_saved_run_is_always_the_same_run_when_read_back(self):
        rng, store = random.Random(1315), Store(self.root)
        word = lambda: "".join(rng.choices("ab_ \"\\\n/é😀{}", k=rng.randrange(6)))
        deep = lambda depth=0: rng.choice([word, lambda: rng.randrange(-5, 99), lambda: rng.random() < 0.5, lambda: None, *([lambda: [deep(depth + 1) for _ in range(rng.randrange(3))], lambda: {word(): deep(depth + 1) for _ in range(rng.randrange(3))}] if depth < 2 else [])])()
        makers = {"str": word, "bool": lambda: rng.random() < 0.5, "int": lambda: rng.randrange(-5, 10**6), "float": lambda: rng.uniform(0, 2e9), "NoneType": lambda: None}

        def of(kind):
            """A value that fits the type in `Run`, as a file with any other is left out."""
            args = get_args(kind)
            if isinstance(kind, UnionType):
                return of(rng.choice(args))
            if (origin := get_origin(kind) or kind) is list:
                return [of(args[0]) if args else deep() for _ in range(rng.randrange(3))]
            if origin is dict:
                return {word(): of(args[1]) if args else deep() for _ in range(rng.randrange(3))}
            return deep() if kind is Any else makers[origin.__name__]()

        left_out = {"repo", "key", "folder", "pipeline", "step"}
        named = [(one.name, partial(of, one.type)) for one in fields(Run) if one.name not in left_out]
        used = set()
        for _ in range(200):
            run = made(str(rng.randrange(9)))
            for name, make in rng.sample(named, 25):
                setattr(run, name, make())
                used.add(name)
            store.save(run)
            self.assertEqual(store.load("r", run.key), run)
        self.assertEqual(used, {name for name, _ in named})


class Command(Folder):
    def test_with_no_commit_to_take_it_from_it_gives_the_script_or_the_page(self):
        script = self.home / "clone" / "scripts" / "move_state.py"
        self.assertEqual(old_names.command(self.home / "clone"), "")
        script.parent.mkdir(parents=True)
        script.write_text("", encoding="utf-8")
        self.assertEqual(old_names.command(self.home / "clone"), f"python3 {script}")
        with mock.patch.object(old_names, "CHECKOUT", self.home / "none"):
            self.assertIn("`scripts/move_state.py` in a checkout of workshop", old_names.way_out(["x"]))

    def test_a_checkout_with_a_space_in_its_path_is_quoted(self):
        clone = self.home / "my clone"
        subprocess.run(["git", "init", "-q", str(clone)], check=True)
        subprocess.run(["git", "-C", str(clone), "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "--allow-empty", "-m", "x"], check=True)
        self.assertIn(f"--checkout '{clone}'", old_names.command(clone))


if __name__ == "__main__":
    unittest.main()
