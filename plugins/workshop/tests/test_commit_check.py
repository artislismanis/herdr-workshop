"""The `pre-commit` hook of a run's worktree, which refuses a commit that looks like it holds a secret."""

import isolation  # noqa: F401
import random
import re
import string
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import test_base_push_hook as base_push  # noqa: E402
from test_base_push_hook import git, hook  # noqa: E402
from test_leaks import BODY, VALUE  # noqa: E402
from workshop import pushes  # noqa: E402
from workshop.commit_check import refused_lines  # noqa: E402
from workshop.engine_safety import Safety  # noqa: E402
from workshop.tools import Tools  # noqa: E402

# Joined at run time, so no line here looks like a secret.
TOKEN = "gh" + "p_" + BODY[:36]
SECRET_LINES = (f"key = {TOKEN}", f'password = "{VALUE}"')
NOT_RUN = "workshop: the check for secrets did not run on this commit. The step still checks it as it ends."
# What stands in for the check where it fails. Each has the diff in hand, so a leak of its errors would show.
DIFF = 'import os, signal, subprocess, sys\ndef main():\n    diff = subprocess.run(["git", "diff", "--cached"], capture_output=True, text=True).stdout\n'
FAILURES = {
    "crashes": DIFF + "    raise RuntimeError(diff)\n",
    "is killed": DIFF + "    print(diff, file=sys.stderr, flush=True)\n    os.kill(os.getpid(), signal.SIGKILL)\n",
    "runs past its time": DIFF + "    print(diff, file=sys.stderr, flush=True)\n    signal.pause()\n",
}


def generated(rng):
    """A line for a file, and the value in it that must never be printed, if any."""
    value = "Zq7" + "".join(rng.choices(string.ascii_letters + string.digits, k=33))
    name = rng.choice(("a", "b", "c"))
    return rng.choice((
        (f"{name} = {rng.randrange(9)}", ""),
        ("", ""),
        (f"{name} = {'gh' + 'p_' + value}", "gh" + "p_" + value),
        (f'{name}_token = "{value}"', value),
    ))


class Repo(unittest.TestCase):
    setUp = base_push.Hook.setUp
    keep = base_push.Hook.keep
    at = base_push.Hook.at

    def write(self, name, *lines):
        path = self.work / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("".join(f"{line}\n" for line in lines), encoding="utf-8")
        git(self.work, "add", "--", name)

    def commit(self, *args):
        return git(self.work, "commit", "-q", "-m", "more", *args, check=False)

    def past_the_hook(self, *args):
        git(self.work, "-c", "core.hooksPath=/nowhere", "commit", "-q", "-m", "past", *args)

    def head(self):
        return git(self.work, "rev-parse", "HEAD").stdout.strip()

    def assert_refused(self, lines, *args, secrets=(TOKEN, VALUE)):
        head = self.head()
        done = self.commit(*args)
        self.assertNotEqual(done.returncode, 0, done.stderr)
        self.assertEqual(self.head(), head)
        self.assertEqual({line.strip() for line in done.stderr.splitlines() if line.startswith("  ")}, set(lines), done.stderr)
        for secret in secrets:
            self.assertNotIn(secret, done.stdout + done.stderr)
        return done.stderr

    def assert_committed(self, *args):
        head = self.head()
        done = self.commit(*args)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertNotEqual(self.head(), head)
        self.assertEqual(done.stdout + done.stderr, "")


class Refusals(Repo):
    def setUp(self):
        super().setUp()
        self.keep()

    def test_a_token_and_a_named_value_are_refused(self):
        for line in SECRET_LINES:
            with self.subTest(line=line[:3]):
                self.write("a.py", line)
                self.assert_refused(["a.py:1"])

    def test_each_line_of_each_file_is_named(self):
        self.write("a.py", "x = 1", SECRET_LINES[0], "y = 2", SECRET_LINES[1])
        self.write("b/c.py", SECRET_LINES[1])
        self.assert_refused(["a.py:2", "a.py:4", "b/c.py:1"])

    def test_a_setting_that_strips_blank_lines_keeps_the_numbers_right(self):
        self.write("a.py", "", "x = 1", "", "")
        self.assert_committed()
        git(self.main, "config", "diff.suppressBlankEmpty", "true")
        self.write("a.py", "", SECRET_LINES[0], "", SECRET_LINES[1], "")
        self.assert_refused(["a.py:2", "a.py:4"])

    def test_the_message_says_what_to_do_and_its_placeholder_passes(self):
        self.write("a.py", *SECRET_LINES)
        state = lambda: (git(self.work, "ls-files", "--stage").stdout, (self.work / "a.py").read_text())
        before = state()
        said = self.assert_refused(["a.py:1", "a.py:2"])
        self.assertEqual(state(), before)
        self.assertIn("Take a real secret out.", said)
        self.assertIn("In a test, use a plain placeholder", said)
        self.assertNotRegex(said, r"(?i)\b(split|part|parts|join|concat|build|--no-verify)")
        placeholder = re.search(r"such as `([^`]+)`", said)[1]
        self.write("a.py", SECRET_LINES[0].replace(TOKEN, placeholder), SECRET_LINES[1].replace(VALUE, placeholder))
        self.assert_committed()

    def test_what_is_to_be_committed_is_read_and_not_the_disk(self):
        self.write("a.py", "x = 1")
        (self.work / "a.py").write_text(SECRET_LINES[0] + "\n")
        self.assert_committed()
        self.assert_refused(["a.py:1"], "-a")
        self.assert_refused(["a.py:1"], "a.py")
        git(self.work, "add", "a.py")
        (self.work / "a.py").write_text("x = 1\n")
        self.assert_refused(["a.py:1"])

    def test_an_odd_path_comes_out_as_it_is_on_disk(self):
        names = ["with space/a b.py", 'qu"ote.py', "accént.py"]
        for name in names:
            self.write(name, "x = 1", SECRET_LINES[0])
        self.assert_refused([f"{name}:2" for name in names])

    def test_a_binary_file_or_other_text_does_not_break_it(self):
        (self.work / "blob.bin").write_bytes(b"\0\1\2" + SECRET_LINES[0].encode())
        (self.work / "old.txt").write_bytes(b"caf\xe9\n")
        git(self.work, "add", "blob.bin", "old.txt")
        self.assert_committed()
        (self.work / "old.txt").write_bytes(b"caf\xe9\n" + SECRET_LINES[0].encode() + b" \xff\n")
        git(self.work, "add", "old.txt")
        self.assert_refused(["old.txt:2"])

    def test_a_second_run_says_the_same_and_changes_nothing(self):
        self.write("a.py", SECRET_LINES[0])
        (self.work / "a.py").write_text("x = 1\n")

        def state():
            status = git(self.work, "status", "--porcelain").stdout
            index = Path(git(self.work, "rev-parse", "--absolute-git-dir").stdout.strip()) / "index"
            return status, index.read_bytes(), (self.work / "a.py").read_text()

        before = state()
        first, second = (subprocess.run([*pushes.CHECK, "0"], cwd=self.work, capture_output=True, text=True) for _ in range(2))
        self.assertEqual((first.returncode, first.stdout), (second.returncode, second.stdout))
        self.assertIn("a.py:1", first.stdout)
        self.assertEqual(state(), before)

    def test_an_amend_reads_only_what_is_new_to_the_commit(self):
        self.write("a.py", SECRET_LINES[0], "x = 1")
        self.past_the_hook()
        self.write("a.py", "x = 1")
        self.past_the_hook()
        self.write("a.py", SECRET_LINES[0], "x = 2")  # the secret line is back to what the commit's parent has
        self.assert_committed("--amend")
        self.write("b.py", SECRET_LINES[1])
        self.assert_refused(["b.py:1"], "--amend")


class Merges(Repo):
    def setUp(self):
        super().setUp()
        self.keep()
        self.write("f.py", "x = ours")
        self.assert_committed()
        (self.main / "f.py").write_text(f"x = theirs\n{SECRET_LINES[0]}\n")
        git(self.main, "add", "f.py")
        git(self.main, "commit", "-q", "-m", "theirs")
        git(self.main, "push", "-q", "origin", "main")
        self.assertNotEqual(git(self.work, "merge", "origin/main", check=False).returncode, 0)

    def test_a_line_the_base_brings_goes_through(self):
        self.write("f.py", "x = both", SECRET_LINES[0])
        self.assert_committed()

    def test_a_line_the_agent_adds_is_refused(self):
        self.write("f.py", "x = both", SECRET_LINES[0], SECRET_LINES[1])
        self.assert_refused(["f.py:3"])

    def test_workshops_own_commit_of_the_merge_goes_through(self):
        self.write("f.py", "x = both", SECRET_LINES[0])
        self.write("mine.py", SECRET_LINES[1])
        self.assertEqual(Tools().commit_all(self.work, "merge"), ["mine.py:1"])
        self.assertEqual(git(self.work, "rev-parse", "-q", "--verify", "MERGE_HEAD", check=False).stdout, "")


class RepoHooks(Repo):
    def run_after_the_check(self, folder):
        hook(folder / "pre-commit", f'echo ran >>"{self.ran}"')
        self.keep()
        self.write("a.py", "x = 1")
        self.assert_committed()
        self.assertEqual(self.ran.read_text(), "ran\n")
        self.write("a.py", SECRET_LINES[0])
        self.assert_refused(["a.py:1"])
        self.assertEqual(self.ran.read_text(), "ran\n")
        hook(folder / "pre-commit", "exit 7")
        self.write("a.py", "x = 2")
        self.assertNotEqual(self.commit().returncode, 0)

    def test_from_the_usual_folder(self):
        self.run_after_the_check(self.main / ".git" / "hooks")

    def test_from_a_folder_the_repo_names(self):
        git(self.main, "config", "core.hooksPath", ".husky")
        self.run_after_the_check(self.work / ".husky")


class CheckFails(Repo):
    def broken(self, how):
        """A patch that makes the check fail this way at the next `keep`."""
        if how == "can't start":
            return mock.patch.object(pushes, "CHECK", ("/nowhere/python",))
        package = Path(tempfile.mkdtemp()) / "workshop"
        package.mkdir()
        (package / "__init__.py").write_text("")
        (package / "commit_check.py").write_text(FAILURES[how])
        return mock.patch.object(pushes, "CHECK", (*pushes.CHECK[:-1], str(package.parent)))

    def assert_passes_unchecked(self, how, lines):
        with self.broken(how), mock.patch.object(pushes, "CHECK_SECONDS", 1 if how == "runs past its time" else 10):
            self.keep()
        self.write("a.py", *(line for line, _ in lines))
        head = self.head()
        done = self.commit()
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertNotEqual(self.head(), head)
        self.assertEqual(done.stdout + done.stderr, NOT_RUN + "\n")

    def test_a_commit_goes_through_and_the_hook_of_the_repo_runs(self):
        hook(self.main / ".git" / "hooks" / "pre-commit", f'echo ran >>"{self.ran}"')
        for count, how in enumerate(("can't start", *FAILURES), 1):
            with self.subTest(how=how):
                self.assert_passes_unchecked(how, [(f"n = {count}", ""), (SECRET_LINES[1], VALUE)])
                self.assertEqual(self.ran.read_text(), "ran\n" * count)

    def test_no_generated_value_is_printed_by_a_failed_check(self):
        for seed in range(12):
            rng = random.Random(seed)
            with self.subTest(seed=seed):
                self.assert_passes_unchecked(("crashes", "is killed")[seed % 2], [(f"seed = {seed}", ""), *(generated(rng) for _ in range(5))])

    def test_the_step_still_stops_as_it_ends(self):
        since = self.head()
        self.assert_passes_unchecked("crashes", [(SECRET_LINES[0], TOKEN)])
        run = SimpleNamespace(unchecked=since, worktree=str(self.work), base="main")
        with self.assertRaisesRegex(Exception, r"committed what looks like a secret: a\.py:1\."):
            Safety._check_secrets(SimpleNamespace(tools=Tools()), run, {"id": "build"})

    def test_a_run_under_way_gets_the_check_at_its_next_start(self):
        with mock.patch.object(pushes, "SCRIPT", "#!/bin/sh\nexit 0\n"):
            self.keep()
        self.write("a.py", SECRET_LINES[0])
        self.assert_committed()
        self.keep()
        self.write("b.py", SECRET_LINES[0])
        self.assert_refused(["b.py:1"])


class GeneratedHistories(Repo):
    """Plain commits, amends and merges of the base, with lines made up from a seed."""

    def test_the_hook_refuses_only_what_the_step_end_finds_and_prints_no_value(self):
        refused = 0
        for seed in range(36):
            rng, mode = random.Random(seed), ("plain", "amend", "merge")[seed % 3]
            with self.subTest(seed=seed, mode=mode):
                refused += self.one_history(rng, mode)
        self.assertGreater(refused, 12)

    def one_history(self, rng, mode):
        self.setUp()
        pool = [generated(rng) for _ in range(6)]
        secrets = [secret for _, secret in pool if secret]
        files = lambda: {name: [line for line, _ in rng.choices(pool, k=rng.randrange(1, 6))] for name in ("a.py", "b c.py")}

        def put(folder, contents):
            for name, lines in contents.items():
                (folder / name).write_text("".join(f"{line}\n" for line in lines))
            git(folder, "add", "-A")

        def commit_in(folder):
            git(folder, "commit", "-q", "--allow-empty", "-m", "made")

        put(self.main, files())
        commit_in(self.main)
        git(self.work, "merge", "-q", "--no-edit", "main")
        if mode != "plain":
            put(self.work, files())
            commit_in(self.work)
        if mode == "merge":
            put(self.main, files())
            commit_in(self.main)
            git(self.main, "push", "-q", "origin", "main")
            git(self.work, "merge", "--no-commit", "--no-ff", "origin/main", check=False)
        else:
            git(self.main, "push", "-q", "origin", "main")
        put(self.work, files())
        self.keep()
        args = ["--allow-empty", *(["--amend"] if mode == "amend" else [])]
        since = self.head()
        found = refused_lines(self.work, mode == "amend")
        self.assertEqual(refused_lines(self.work, mode == "amend"), found)
        if found:
            self.assert_refused(found, *args, secrets=secrets)
            self.past_the_hook(*args)
        else:
            self.assert_committed(*args)
        ends = Tools().secrets_committed(self.work, since, "main")
        if mode == "plain":
            self.assertEqual(sorted(found), ends)
        else:
            self.assertLessEqual(set(found), set(ends))
        return bool(found)


if __name__ == "__main__":
    unittest.main()
