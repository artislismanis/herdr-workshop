"""Workshop installed as a herdr plugin, with none of the workbench: the build that links the command, worktrees, reviews and updates."""

import isolation  # noqa: F401
import contextlib
import io
import os
import random
import shutil
import subprocess
import tempfile
import tomllib
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from board_fakes import run as saved_run
import test_engine_reviews  # the module, so its tests don't run here too
from fakes import Case
from test_updates import Clone
from workshop import finishing, updates
from workshop.features import focus, install
from workshop.doctor import up_to_date
from workshop.shell import ToolError
from workshop.tools import Tools

PLUGIN = Path(__file__).resolve().parents[1]
MANAGED = "plugins/github-installations/workshop-0a1b"


class Build(unittest.TestCase):
    def setUp(self):
        self.home = Path(tempfile.mkdtemp()) / "a home"
        self.link = self.home / ".local/bin/workshop"
        self.link.parent.mkdir(parents=True)

    def copy(self, name="1-0"):
        """The plugin where herdr puts it, with a new folder for each install."""
        root = self.home / ".config/herdr" / MANAGED / name / "checkout/plugins/workshop"
        shutil.copytree(PLUGIN, root, ignore=shutil.ignore_patterns("tests", "evals", "__pycache__"))
        return root

    def build(self, root):
        (step,) = tomllib.loads((root / "herdr-plugin.toml").read_text())["build"]
        return subprocess.run(step["command"], cwd=root, env={"HOME": str(self.home), "PATH": "/usr/bin:/bin"}, capture_output=True, text=True)

    def built(self, root):
        done = self.build(root)
        self.assertEqual((done.returncode, done.stderr), (0, ""))
        self.assertEqual(os.readlink(self.link), str(root / "bin/workshop"))
        self.assertEqual([f.name for f in self.link.parent.iterdir()], ["workshop"])

    def refused(self, root, said):
        done = self.build(root)
        self.assertNotEqual(done.returncode, 0)
        self.assertIn(said, done.stderr)

    def test_the_command_works_through_the_link_the_build_makes(self):
        shutil.rmtree(self.home / ".local")
        self.built(self.copy())
        done = subprocess.run([str(self.link), "help"], env={"HOME": str(self.home), "PATH": "/usr/bin:/bin"}, capture_output=True, text=True)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIn("Usage: workshop", done.stdout)

    def test_any_run_of_installs_ends_at_the_last_one_and_a_second_build_changes_nothing(self):
        draw = random.Random(621)
        roots = [self.copy(f"{n}-0") for n in range(4)]
        for _ in range(40):
            root = draw.choice(roots)
            match draw.randrange(4):
                case 0:
                    self.link.unlink(missing_ok=True)
                case 1:
                    self.link.unlink(missing_ok=True)
                    self.link.symlink_to(self.home / "gone/bin/workshop")
            self.built(root)
            before = self.link.lstat()
            self.built(root)
            self.assertEqual((self.link.lstat().st_ino, self.link.lstat().st_mtime_ns), (before.st_ino, before.st_mtime_ns))

    def test_an_update_moves_the_link_even_where_the_old_folder_is_gone(self):
        first, second, third = self.copy("1-0"), self.copy("2-0"), self.copy("3-0")
        self.built(first)
        self.built(second)
        shutil.rmtree(second)
        self.built(third)

    def test_a_file_or_a_link_into_a_clone_stays(self):
        root, clone = self.copy(), self.home / "clone/bin/workshop"
        clone.parent.mkdir(parents=True)
        clone.write_text("theirs")
        self.link.symlink_to(clone)
        self.refused(root, str(clone))
        self.assertEqual(os.readlink(self.link), str(clone))
        self.link.unlink()
        self.link.write_text("mine")
        self.refused(root, str(self.link))
        self.assertEqual(self.link.read_text(), "mine")

    def test_the_link_is_never_missing_during_an_update(self):
        first, second = self.copy("1-0"), self.copy("2-0")
        self.built(first)
        bin_ = self.home / "stand-ins"
        bin_.mkdir()
        seen = self.home / "seen"
        for tool in ("ln", "mv", "rm"):  # each looks at the link before and after the real one
            (bin_ / tool).write_text(f'#!/bin/bash\nreadlink "{self.link}" >>"{seen}" || echo none >>"{seen}"\n/usr/bin/{tool} "$@"\ncode=$?\nreadlink "{self.link}" >>"{seen}" || echo none >>"{seen}"\nexit $code\n')
            (bin_ / tool).chmod(0o755)
        done = subprocess.run(["bash", "bin/link-command"], cwd=second, env={"HOME": str(self.home), "PATH": f"{bin_}:/usr/bin:/bin"}, capture_output=True, text=True)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(set(seen.read_text().splitlines()), {str(root / "bin/workshop") for root in (first, second)})

    def test_an_old_or_missing_python_stops_the_build(self):
        root = self.copy()
        script = root / "bin/link-command"
        text, old = script.read_text(), self.home / "python3"
        # Runs the script's own check on a Python that says it is 3.10.
        old.write_text('#!/bin/bash\nexec /usr/bin/python3 -c "import sys; sys.version_info = (3, 10, 9); exec(sys.argv[1])" "$2"\n')
        old.chmod(0o755)
        for python in (old, self.home / "nothing"):
            with self.subTest(python.name):
                script.write_text(text.replace("/usr/bin/python3 -c", f"'{python}' -c"))
                self.refused(root, "Python 3.11")
                self.assertFalse(self.link.is_symlink())


class Worktrees(unittest.TestCase):
    """The guard in session_token.py knows a run worktree by its folder."""

    def setUp(self):
        self.home = Path(tempfile.mkdtemp())
        self.repo = self.home / "repo"
        for argv in (["init", "-q", "-b", "main", str(self.repo)], ["-C", str(self.repo), "commit", "-q", "--allow-empty", "-m", "One"], ["-C", str(self.repo), "remote", "add", "origin", str(self.repo)]):
            subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", *argv], check=True)
        bin_ = self.home / "bin"
        bin_.mkdir()
        # Fills in the template from its variable, as wt does, and puts a worktree beside the repo with none.
        (bin_ / "wt").write_text('''#!/usr/bin/python3
import json, os, re, subprocess, sys
name = sys.argv[3] if sys.argv[2] == "--create" else sys.argv[2]
name = "theirs/" + name[3:] if name.startswith("pr:") else name
path = os.environ.get("WORKTRUNK_WORKTREE_PATH", "../{{ repo }}.{{ branch | sanitize }}")
path = path.replace("{{ repo }}", "repo").replace("{{ branch | sanitize }}", re.sub(r"[/\\\\]", "-", name))
path = os.path.abspath(os.path.expanduser(path))
subprocess.run(["git", "worktree", "add", "-q", "-b", name, path], check=True)
print(json.dumps({"path": path}))
''')
        (bin_ / "wt").chmod(0o755)
        env = mock.patch.dict(os.environ, {"HOME": str(self.home), "PATH": f"{bin_}:{os.environ['PATH']}"})
        env.start()
        self.addCleanup(env.stop)

    def test_every_worktree_is_under_the_folder_the_guard_knows(self):
        draw, root = random.Random(621), self.home / ".herdr/worktrees"
        for n in range(25):
            name = "".join(draw.choices("abcXYZ019-_./", k=draw.randrange(1, 12))).strip("./-").replace("..", ".").replace("//", "/").replace("/.", "/").replace("./", "/")
            with self.subTest(name):
                self.assertIn(root, Tools().worktree(self.repo, f"w{n}{name}", "main").parents)
                path, branch = Tools().pr_worktree(self.repo, str(n + 1), "main")
                self.assertIn(root, path.parents)
                self.assertEqual(branch, f"theirs/{n + 1}")

    @unittest.skipUnless(shutil.which("wt"), "needs the real wt")
    def test_the_real_wt_puts_it_there_with_no_config_and_over_a_persons_own(self):
        (self.home / "bin/wt").unlink()
        config = self.home / ".config/worktrunk/config.toml"
        config.parent.mkdir(parents=True)
        with mock.patch.dict(os.environ, {"XDG_CONFIG_HOME": str(self.home / ".config")}):
            for branch, own in (("feat/one", ""), ("feat/two", f'worktree-path = "{self.home}/own/{{{{ branch | sanitize }}}}"\n')):
                config.write_text(own)
                self.assertEqual(Tools().worktree(self.repo, branch, "main"), self.home / ".herdr/worktrees/repo" / branch.replace("/", "-"))


def without_hunk(test, tools):
    """Has the fake open a review with the real calls, in a home with no hunk and no scripts."""
    for name in ("open_review", "review_open", "replace_notes", "load_threads"):
        setattr(tools, name, getattr(Tools(), name))
    home = tempfile.mkdtemp()
    env = mock.patch.dict(os.environ, {"HOME": home, "PATH": "/usr/bin:/bin"})
    env.start()
    test.addCleanup(env.stop)


class Delivery(Case):
    def test_it_ends_with_its_draft_pr_with_no_hunk_and_no_scripts(self):
        without_hunk(self, self.tools)
        run = self.to_verify()
        run = self.finish_agent(run, run.step_agent, "ai-review", "VERDICT: PASS\n")
        self.assertEqual((run.stands, self.tools.created), ("finished", 1))
        self.assertTrue(run.pr)


class PrReview(unittest.TestCase):
    setUp, start, to_review, URL, details = (vars(test_engine_reviews.Reviews)[name] for name in ("setUp", "start", "to_review", "URL", "details"))

    def test_it_opens_with_no_script_for_the_threads(self):
        self.tools.load_threads = Tools().load_threads
        with mock.patch.dict(os.environ, {"HOME": tempfile.mkdtemp()}):
            run = self.to_review(self.start())
        self.assertEqual(run.stands, "finished")
        events = [event["type"] for event in self.engine.store.history()]
        self.assertIn("review", events)
        self.assertNotIn("review_failed", events)


class Posting(unittest.TestCase):
    def test_a_review_with_no_script_to_post_it_says_so_and_fails(self):
        said = io.StringIO()
        with mock.patch.dict(os.environ, {"HOME": tempfile.mkdtemp()}), contextlib.redirect_stderr(said):
            self.assertEqual(finishing.post_review("/w"), 1)
        self.assertIn("nothing was posted", said.getvalue())


class Updating(Clone):
    """A copy herdr installed: a detached clone in a folder herdr owns."""

    def setUp(self):
        super().setUp()
        there = self.root / MANAGED / "1-0/checkout"
        there.parent.mkdir(parents=True)
        self.clone.rename(there)
        self.clone = there
        self.git(there, "checkout", "-q", "--detach")
        self.link.unlink()
        self.link.symlink_to(there / "plugins/workshop/bin/workshop")
        self.merge("A fix")
        for name, value in (("CHECKOUT", there), ("LINK", self.link)):
            patcher = mock.patch.object(updates, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)

    def test_the_update_command_changes_nothing_and_names_the_one_of_herdr(self):
        self.store.save(saved_run("7", "finished"))
        with self.assertRaisesRegex(ToolError, updates.PLUGIN_UPDATE) as refused:
            self.update()
        self.assertNotIn("checkout main", str(refused.exception))
        self.assertEqual((self.head(self.clone), self.lines()), (self.first, []))

    def test_doctor_and_focus_name_it_where_commits_are_missing(self):
        found = up_to_date(self.clone, self.store)
        self.assertTrue(found.ok)
        self.assertIn(f"A fix. To install: {updates.PLUGIN_UPDATE}", found.note)
        (line,) = focus.not_installed(SimpleNamespace(engine=SimpleNamespace(store=self.store), cfg={}))
        self.assertIn(f"`{updates.PLUGIN_UPDATE}`", line)

    def test_the_tick_tries_no_install_and_logs_no_failure(self):
        engine = mock.Mock(store=self.store, tools=self.tools)
        self.store.root.mkdir(exist_ok=True)
        said = io.StringIO()
        with contextlib.redirect_stdout(said):
            install.tick_last(engine, {"operator": {"act": ["install"]}}, self.store.root)
        self.assertEqual((said.getvalue(), self.store.read(install.STATE), self.lines(), self.head(self.clone)), ("", {}, [], self.first))
        self.tools.notify.assert_not_called()


if __name__ == "__main__":
    unittest.main()
