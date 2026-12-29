"""The way of a machine to format 3: the tick goes back, and then a person moves the files in one sitting. docs/how-to/move-saved-files.md has its steps."""

import isolation  # noqa: F401
import contextlib
import importlib.util
import io
import json
import os
import random
import re
import shutil
import subprocess
import unittest
from pathlib import Path
from unittest import mock

import test_move_state as base
from test_tick_install import Ticking
from workshop import store as store_module
from workshop import updates
from workshop.__main__ import main
from workshop.features import install
from workshop.pipeline import load
from workshop.shell import ToolError
from workshop.store import Store, UnknownFormat

REPO = Path(__file__).resolve().parents[3]
PAGE = REPO / "docs/how-to/move-saved-files.md"
STEPS = re.findall(r"^(\d+)\. (.*)$", PAGE.read_text(encoding="utf-8").split("## Move the files")[1].split("## Undo the move")[0], re.MULTILINE)
LIST_THE_MOVE = re.search(r"```bash\n(.*?)```", PAGE.read_text(encoding="utf-8"), re.DOTALL)[1]
# The real check of the saved files and the config, by the code of the clone. The rest of the doctor needs a real machine.
NEW_DOCTOR = """#!/bin/sh
echo "doctor $(git rev-parse --short HEAD) $*" >> "$LOG"
exec python3 -E -B -P -c 'import sys
sys.path.insert(0, sys.argv[1])
from workshop.__main__ import bad_config, config, say_result, state_root
from workshop.doctor import Result, saved_files
found = [*([Result("config", False, bad)] if (bad := bad_config(config())) else []), *saved_files(state_root())]
for one in found:
    say_result(one)
sys.exit(not all(one.ok for one in found))' "$(dirname "$0")/.."
"""
OLD_CONFIG = '[repos]\n[lead]\nact = ["install"]\n'
NEW_CONFIG = '[repos]\n[operator]\nact = ["install"]\n'
COPIED = dict.fromkeys(("records/.lock", "records/shop--K-1.copied", "records/shop--K-2.copied"), b"")  # what the first load by this version adds


class Machine(Ticking):
    """A clone at the old version, with old saved files, and the real code of this one on `main`."""

    def setUp(self):
        super().setUp()
        self.home, self.config = self.root / "home", self.root / "cfg/config.toml"
        self.home.mkdir()
        self.config.parent.mkdir()
        self.config.write_text(OLD_CONFIG, encoding="utf-8")
        env = mock.patch.dict(os.environ, {"HOME": str(self.home), "XDG_STATE_HOME": str(self.root / "xdg"), "WORKSHOP_CONFIG": str(self.config), **dict.fromkeys(("WORKSHOP_PIPELINES", "WORKSHOP_PROMPTS", "WORKSHOP_REPOS"), str(self.root / "cfg"))})
        env.start()
        self.addCleanup(env.stop)
        self.state = self.root / "xdg" / "workshop"
        (self.state / "runs").mkdir(parents=True)
        self.store = self.engine.store = Store(self.state)
        shutil.copytree(REPO / "plugins/workshop/workshop", self.origin / "plugins/workshop/workshop", ignore=shutil.ignore_patterns("__pycache__"))
        shutil.copytree(REPO / "scripts", self.origin / "scripts", ignore=shutil.ignore_patterns("__pycache__"))
        for name in ("steps.toml", "pipelines", "profiles.toml"):
            found = REPO / "plugins/workshop" / name
            (shutil.copytree if found.is_dir() else shutil.copy)(found, self.origin / "plugins/workshop" / name)
        (self.origin / "plugins/workshop/bin/workshop").write_text(NEW_DOCTOR, encoding="utf-8")
        self.new = self.change("Format 3")

    def put(self, name, content):
        path = self.state / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("".join(json.dumps(line) + "\n" for line in content) if isinstance(content, list) else json.dumps(content, indent=2), encoding="utf-8")

    def fill(self, number):
        """Saved files in format 1 or 2, with one live run and one that ended."""
        run = base.run("K-1", "running", sent_back="implement", sent_back_by="person"), base.run("K-2", "done", landed="merged", outcome="merged")
        log = [base.event("step", step="implement", state="done"), base.event("landed", state="merged") | {"key": "K-2"}]
        if number == 2:
            names = base.move_state.Names(self.state, base.move_state.load(base.move_state.TABLES))
            run, log = [names.run(one) for one in run], [names.event(one) for one in log]
        for key, one in zip(("K-1", "K-2"), run):
            self.put(f"runs/shop--{key}.json", one)
        self.put("events.jsonl", log)
        self.put("runs/shop--K-1/ticket.json", {"ticket": {"key": "K-1"}})
        self.put("landed.json", {})
        self.put("lead/CLAUDE.md", {})
        self.before = self.saved()

    def saved(self):
        """Each file but the records of the install and the lock. A line that the tick logged is left out too."""
        kept = {str(path.relative_to(self.state)): path.read_bytes() for path in self.state.rglob("*") if path.is_file() and not path.name.startswith("workshop-") and path.name != "lock" and "queue" not in path.parts}
        kept["events.jsonl"] = b"".join(line for line in kept["events.jsonl"].splitlines(keepends=True) if b"check_failed" not in line)
        return kept

    @contextlib.contextmanager
    def old_version(self, number=2):
        """This process as the version that reads that format, which has no records folder."""
        with mock.patch.object(store_module, "FORMAT", number), mock.patch.object(Store, "check_moved", lambda self: None), mock.patch.object(Store, "_copy_records", lambda self, run: None):
            yield

    def tick(self, number=2):
        """The two parts of a tick that count here: its work on the runs, and then the install."""
        with self.old_version(number), contextlib.redirect_stdout(io.StringIO()):
            self.work(self.engine)
            install.tick_last(self.engine, {"repos": {}, "operator": {"act": ["install"]}}, self.state)

    def went_back(self):
        self.assertEqual((self.state_of_clone(), self.saved()), ((self.first, "main", ""), self.before))

    def state_of_clone(self):
        return self.head(self.clone), self.git(self.clone, "branch", "--show-current"), self.git(self.clone, "status", "--porcelain")

    def sh(self, text):
        done = subprocess.run(["bash", "-c", "set -e\n" + text], cwd=self.root, capture_output=True, text=True)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        return done.stdout

    def script(self, copy):
        """The script in this copy, with a list of processes that holds nothing of workshop, as this machine can run the real one."""
        spec = importlib.util.spec_from_file_location("copied", copy / "scripts/move_state.py")
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        (alone := self.root / "proc" / "1").mkdir(parents=True, exist_ok=True)
        (alone / "cmdline").write_bytes(b"/sbin/init\0")
        if not (alone / "cwd").is_symlink():
            (alone / "cwd").symlink_to("/")
        module.PROC, module.TIMERS = self.root / "proc", ()
        return module

    def run_script(self, module, *args):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = module.main(["--checkout", str(self.clone), *args])
        return code, out.getvalue()


class GoesBack(Machine):
    def test_the_tick_installs_it_and_the_doctor_puts_the_old_version_back(self):
        for number in (1, 2):
            with self.subTest(number):
                self.fill(number)
                self.new = self.merge(f"Again {number}")
                self.work.reset_mock()
                self.tick(number)
                self.went_back()
                self.assertIn(f"doctor {self.new[:7]} doctor --no-launch", self.lines())
                title, said = self.told()[-1]
                self.assertIn(f"{self.new[:7]} wasn't installed", title)
                self.assertIn("The saved files have old names, so nothing was changed.", said)
                self.assertIn("scripts/move_state.py --checkout", said)
                # The next tick doesn't try that commit again, and works on the runs.
                lines, moved = self.lines(), []
                self.work.side_effect = lambda engine: moved.extend(engine.store.all())
                self.tick(number)
                self.work.side_effect = None
                self.went_back()
                self.assertEqual((self.lines(), [run.key for run in moved]), (lines, ["K-1", "K-2"]))

    def test_the_next_tick_moves_a_live_run_on(self):
        self.fill(2)
        self.tick()
        with self.old_version():
            run = self.store.load("shop", "K-1")
            self.assertEqual(run.stands, "working")
            run.pipeline["steps"], run.worktree, run.agent = [next(step for step in load("delivery")["steps"] if step["id"] == "build")], str(self.root), "a"
            self.store.save(run)
        self.work.side_effect = lambda engine: engine.advance(engine.store.load("shop", "K-1"))
        self.tick()
        with self.old_version():
            moved = self.store.load("shop", "K-1")
            self.assertEqual((moved.phase, moved.stands, moved.step_agent), ("prompted", "working", "a-build-1"))

    def test_a_newer_commit_ends_the_same_way(self):
        self.fill(2)
        for title in ("Third", "Fourth"):
            self.tick()
            self.went_back()
            told = len(self.told())
            self.new = self.merge(title)
            self.tick()
            self.went_back()
            self.assertIn(f"doctor {self.new[:7]} doctor --no-launch", self.lines())
            self.assertEqual(len(self.told()), told + 1)

    def printed(self):
        """The command in the failure of the doctor."""
        said = next(line for line in reversed(updates.doctor_faults(self.clone)) if "saved files" in line)
        return re.search(r"run: `([^`]+)`\. docs/", said)[1]

    def test_the_printed_command_runs_as_printed_after_the_clone_went_back(self):
        self.fill(1)
        self.git(self.clone, "fetch", "-q", "origin")
        self.git(self.clone, "merge", "-q", "--ff-only", "origin/main")
        command = self.printed()
        self.git(self.clone, "reset", "-q", "--keep", self.first)
        self.assertFalse((self.clone / "scripts").exists())
        self.assertFalse((self.home / ".cache").exists())
        self.assertNotIn("--one-top-level", command)  # some machines refuse a full path there
        self.sh(command.rpartition(" && ")[0])  # alone too, as it makes the folder it unpacks into
        for _ in range(2):
            out = self.sh(command)
            self.assertIn("runs/shop--K-1.json", out)
            self.assertIn("Change by hand", out)
            self.went_back()
        (copy,) = (self.home / ".cache/workshop-move").iterdir()
        code, out = self.run_script(self.script(copy), "--apply")
        self.assertEqual(code, 0, out)
        self.assertNotEqual(self.saved(), self.before)

    def test_an_install_cut_off_before_its_doctor_is_put_back_by_the_next_tick(self):
        self.fill(2)
        real = updates.attempt

        def killed(argv, *rest):
            if "doctor" in argv:
                raise KeyboardInterrupt
            return real(argv, *rest)

        with mock.patch.object(updates, "attempt", killed), self.assertRaises(KeyboardInterrupt):
            self.tick()
        self.assertEqual(self.head(self.clone), self.new)
        for said in ("was cut off, and it can't read the saved files yet. Went back to", "No install was cut off"):
            with contextlib.redirect_stdout(io.StringIO()) as out, contextlib.redirect_stderr(io.StringIO()) as err:
                self.config.write_text(NEW_CONFIG, encoding="utf-8")
                self.assertEqual(main(["tick"]), 1)
            self.assertIn(said, out.getvalue())
            self.assertIn("move_state.py", err.getvalue())
            self.went_back()

    def test_a_clone_with_changes_of_its_own_is_left_as_it_is(self):
        self.fill(2)
        self.git(self.clone, "fetch", "-q", "origin")
        self.git(self.clone, "merge", "-q", "--ff-only", "origin/main")
        store_module.write_json(self.state / updates.INSTALLED_STATE, {"commit": self.first, "trying": self.new})
        (self.clone / "install.sh").write_text("mine", encoding="utf-8")
        with self.assertRaisesRegex(ToolError, "local changes"):
            updates.out_of_cut_off(self.state, self.clone, self.link)
        self.assertEqual((self.head(self.clone), (self.clone / "install.sh").read_text(encoding="utf-8")), (self.new, "mine"))


class Page(unittest.TestCase):
    def test_the_page_has_the_steps_in_the_order_of_the_sitting(self):
        words = ("schedule off", "write a handover", "Run the command below", "Change by hand", "the lock on --apply is off", "`--apply` added", "merge --ff-only origin/main", "workshop update", "workshop schedule")
        at = [next(int(number) for number, text in STEPS if word in text) for word in words[:-1]] + [max(int(number) for number, text in STEPS if words[-1] in text)]
        self.assertEqual(at, sorted(set(at)))
        self.assertEqual(at[-1], len(STEPS))

    def test_the_schedule_goes_off_before_each_apply_and_on_after_it(self):
        text = PAGE.read_text(encoding="utf-8")
        self.assertIn("move_state.py --checkout <checkout> --apply", text)
        for part in text.split("## Move the files")[1].split("## Undo the move"):
            off, apply, on = (part.index(word) for word in ("`workshop schedule off`", "--apply` added", "`workshop schedule 5min`"))
            self.assertLess(off, apply)
            self.assertLess(apply, on)

    def test_the_command_on_the_page_makes_its_own_folder(self):
        self.assertNotIn("--one-top-level", LIST_THE_MOVE)  # some machines refuse a full path there
        made, unpacked = re.search(r"^mkdir -p (\S+)\n.* \| tar -x -C (\S+)$", LIST_THE_MOVE, re.MULTILINE).groups()
        self.assertEqual(made, unpacked)


class Sitting(Machine):
    def listed(self):
        """Step 4, as it stands on the page."""
        out = self.sh(LIST_THE_MOVE.replace("<checkout>", str(self.clone)))
        return self.script(self.home / ".cache/workshop-move/main"), out

    def update(self):
        self.git(self.clone, "merge", "-q", "--ff-only", "origin/main")
        return updates.update(Store(self.state), self.tools, self.clone, self.link)

    def ends_well(self):
        self.assertEqual(self.head(self.clone), self.new)
        self.assertEqual(updates.doctor_faults(self.clone), [])
        self.assertEqual({run.key: run.stands for run in Store(self.state).all()}, {"K-1": "working", "K-2": "finished"})
        self.assertEqual(Store(self.state).load("shop", "K-1").sender, "build")
        after = {name for name in self.saved() if not name.startswith("before-move-")}
        self.assertEqual(after, {"runs/shop--K-1.json", "runs/shop--K-2.json", "runs/shop--K-1/work-item.json", "events.jsonl", "merged-prs.json", "principal/CLAUDE.md", "moved.json", *COPIED})

    def test_the_whole_sitting_ends_on_the_new_version_with_a_doctor_that_passes(self):
        for number in (1, 2):
            with self.subTest(number):
                self.fill(number)
                self.tick(number)
                self.went_back()
                module, out = self.listed()
                self.assertIn("Change by hand", out)
                self.assertNotIn("the lock on --apply is on", out)
                self.went_back()
                self.config.write_text(NEW_CONFIG, encoding="utf-8")
                code, out = self.run_script(module)
                self.assertEqual((code, "Stop these" in out, "Change by hand" in out, "the lock on --apply is off" in out), (0, False, False, True), out)
                self.went_back()
                code, out = self.run_script(module, "--apply")
                self.assertEqual(code, 0, out)
                self.assertIn(updates.INSTALLED, self.update())
                self.ends_well()
                self.setUp()  # a second machine

    def test_until_the_move_the_page_never_ends_on_the_new_version(self):
        """The order counts: the update before the move goes back."""
        self.fill(2)
        self.tick()
        self.config.write_text(NEW_CONFIG, encoding="utf-8")
        self.listed()
        self.git(self.clone, "merge", "-q", "--ff-only", "origin/main")
        with self.assertRaisesRegex(UnknownFormat, "move_state.py"):
            updates.update(Store(self.state), self.tools, self.clone, self.link)
        self.assertEqual(self.saved(), self.before)

    def test_a_sitting_cut_off_anywhere_ends_well_when_the_step_runs_again(self):
        rng = random.Random(1315)
        for number, stop in ((1, rng.randrange(1, 6)), (2, rng.randrange(1, 6)), (2, rng.randrange(6, 12))):
            with self.subTest(number=number, stop=stop):
                self.fill(number)
                self.tick(number)
                self.config.write_text(NEW_CONFIG, encoding="utf-8")
                module, _ = self.listed()
                made, real = [], os.replace

                def replace(*args, **kwargs):
                    if len(made) == stop:
                        raise KeyboardInterrupt
                    made.append(args)
                    return real(*args, **kwargs)

                with mock.patch.object(os, "replace", replace), contextlib.suppress(KeyboardInterrupt):
                    self.run_script(module, "--apply")
                module, _ = self.listed()
                for _ in range(2):
                    code, out = self.run_script(module, "--apply")
                    self.assertEqual(code, 0, out)
                moved = self.saved()
                self.assertEqual(self.run_script(module, "--apply")[0], 0)
                self.assertEqual(self.saved(), moved)
                # The install fails, so the clone goes back to a version that can't read these files. Steps 8 and 9 run again.
                fail = self.root / f"log.fail-install-{self.new[:7]}"
                fail.write_text("", encoding="utf-8")
                with self.assertRaisesRegex(ToolError, "Went back to"):
                    self.update()
                self.assertEqual((self.head(self.clone), self.saved()), (self.first, moved | COPIED))
                fail.unlink()
                self.assertIn(updates.INSTALLED, self.update())
                self.ends_well()
                self.setUp()


if __name__ == "__main__":
    unittest.main()
