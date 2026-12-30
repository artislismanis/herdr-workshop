import isolation  # noqa: F401
import json
import random
import re
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import test_reply_pushes as pushes
from workshop import checkouts, scanners, tools
from workshop.engine import Engine
from workshop.features import plan_check
from workshop.pipeline import load
from workshop.tools import Tools

git = pushes.git
OTHERS = ("refs/tags/origin/", "refs/heads/origin/", "refs/origin/")  # what git tries ahead of the branch on origin
HOOKS = json.dumps({"hooks": {"Stop": [{"hooks": [{"type": "command", "command": "true"}]}]}})
FILES = ("a.py", "b é.txt", ".env", "CLAUDE.md", ".workshop/standards.md", "docs/adr/0001-a.md")
NAMES = ("main", "feat", "workshop/7", "deep/er/name", "v1.2", "deadbeef", "HEAD-2", "heads/x", "é@b")


def commit(work, **files):
    for name, text in files.items():
        (work / name).parent.mkdir(parents=True, exist_ok=True)
        (work / name).write_text(text, encoding="utf-8")
    git(work, "add", "-A", "-f")
    git(work, "-c", "user.name=t", "-c", "user.email=t@example.test", "commit", "-q", "--allow-empty", "-m", "more")
    return git(work, "rev-parse", "HEAD")


def clone(root, base):
    git(root, "init", "-q", "--bare", "-b", base, "origin.git")
    git(root, "clone", "-q", "origin.git", "work")
    work = root / "work"
    git(work, "checkout", "-q", "-B", base)
    commit(work, **{"start.py": "1\n"})
    git(work, "push", "-q", "origin", base)
    git(work, "remote", "set-head", "origin", base)
    return work


class Shadowed(unittest.TestCase):
    """A branch with one commit to push, and another ref of the same short name on it."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.work = clone(Path(tmp.name), "main")
        git(self.work, "checkout", "-q", "-b", "feat")
        git(self.work, "push", "-q", "origin", "feat")
        self.was = git(self.work, "rev-parse", "HEAD")
        self.fix = commit(self.work, **{".env": "A=1\n", "CLAUDE.md": "rule\n", ".claude/settings.json": HOOKS})

    def test_the_commits_left_to_push_are_counted_past_any_ref_of_that_name(self):
        for kind in OTHERS:
            with self.subTest(kind=kind):
                git(self.work, "update-ref", f"{kind}feat", "HEAD")
                self.assertEqual((Tools().unpushed(self.work, "feat"), Tools().unpushed_commits(self.work, "feat")), (1, [self.fix]))

    def test_the_reads_of_the_base_are_past_a_tag_of_its_name(self):
        git(self.work, "tag", "origin/main", "HEAD")
        t, changed = Tools(), [".claude/settings.json", ".env", "CLAUDE.md"]
        with mock.patch.object(scanners, "leaks", lambda files, whole: (sorted(path for path, _ in files), "")):
            self.assertEqual(t.scan_commits(self.work, "main"), (changed, ""))
        self.assertEqual((t.ahead(self.work, "main"), [row[0] for row in t.changed_lines(self.work, "main")]), (1, changed))
        self.assertEqual((t.rule_changes(self.work, "main"), t.branch_secrets(self.work, "main")), ([".claude/settings.json", "CLAUDE.md"], [".env"]))
        self.assertNotIn(self.fix, [sha for sha, *_ in t.base_log(self.work, "main", 0)])
        self.assertFalse(t.same_work(self.work, self.was, self.fix, "main"))
        self.assertEqual(plan_check.changed(self.work, "main"), changed)

    def test_hooks_that_only_such_a_tag_holds_are_not_trusted(self):
        for name, on_a_pr in (("main", False), ("feat", True)):
            with self.subTest(name=name):
                git(self.work, "tag", f"origin/{name}", "HEAD")
                run = mock.Mock(worktree=str(self.work), repo_path=str(self.work / "none"), base="main", branch="feat", on_a_pr=on_a_pr, hooks_accepted=[])
                self.assertTrue(Engine(Tools(), mock.Mock(), None, None)._untrusted_hooks(run))
                git(self.work, "update-ref", "--no-deref", f"refs/tags/origin/{name}", self.was)


class SameAsTheShortName(unittest.TestCase):
    """With no other ref of the name, each read answers as it did by the short name. The old code is the new code with `origin/<branch>` as the name."""

    def test_on_many_clones_and_branch_names(self):
        rng, t = random.Random(1430), Tools()
        for turn in range(20):
            with self.subTest(turn=turn), tempfile.TemporaryDirectory() as tmp:
                base, branch = rng.sample(NAMES, 2)
                work = clone(Path(tmp), base)

                def some():
                    return commit(work, **{name: f"{rng.random()}\n" for name in rng.sample(FILES, rng.randint(0, 3))})

                git(work, "checkout", "-q", "-b", branch)
                made = [git(work, "rev-parse", "HEAD"), *(some() for _ in range(rng.randint(1, 4)))]
                git(work, "push", "-q", "origin", f"{rng.choice(made)}:refs/heads/{branch}")
                if rng.random() < 0.5:  # the base moves on
                    git(work, "checkout", "-q", base)
                    commit(work, **{"base.py": "2\n"})
                    git(work, "push", "-q", "origin", base)
                    git(work, "checkout", "-q", branch)
                git(work, "fetch", "-q", "origin")
                was = rng.choice(made)
                reads = [
                    lambda: t.unpushed(work, branch),
                    lambda: t.unpushed_commits(work, branch),
                    lambda: t.ahead(work, base),
                    lambda: t.changed_lines(work, base),
                    lambda: t.rule_changes(work, base),
                    lambda: t.branch_secrets(work, base),
                    lambda: t.scan_commits(work, base),
                    lambda: t.base_log(work, base, 0),
                    lambda: t.same_work(work, was, made[-1], base),
                    lambda: plan_check.changed(work, base),
                    # What the engine, doctor, the checkouts and the feature files do with the name they build.
                    *(lambda ref=ref: ([t.file_at(work, ref(), file) for file in FILES], t.listed_at(work, ref(), "docs/adr"), t.own_commits(work, ref()), t.head(work, ref()), t.head(work, f"{ref()}...HEAD")) for ref in (lambda: tools.tracking_ref(base), lambda: tools.tracking_ref(branch))),
                ]
                with mock.patch.object(scanners, "leaks", lambda files, whole: (sorted(path for path, _ in files), "")):
                    new = [read() for read in reads]
                    with mock.patch.object(tools, "tracking_ref", lambda name: f"origin/{name}"), mock.patch.object(plan_check, "tracking_ref", lambda name: f"origin/{name}"):
                        old = [read() for read in reads]
                self.assertEqual(new, old, (base, branch))
                short = git(work, "symbolic-ref", "--short", "refs/remotes/origin/HEAD").removeprefix("origin/")  # the old default_branch
                self.assertEqual(checkouts.default_branch(work, "other"), short)


class Source(unittest.TestCase):
    def test_no_module_hands_git_a_branch_on_origin_by_its_short_name(self):
        kept = ("isn't merged into", "no origin/", "{path}: origin/", "in (tracking_ref(branch)")  # text for a person, and an older review pane
        lines = [line for path in Path(tools.__file__).parent.rglob("*.py") for line in path.read_text(encoding="utf-8").splitlines()]
        self.assertEqual([line for line in lines if re.search(r"(?<![\w}]/)origin/\{", line) and not any(text in line for text in kept)], [])


class ConflictFix(pushes.OnRealGit):
    def test_a_tag_named_as_the_branch_still_lets_a_drafts_conflict_fix_be_pushed(self):
        self.tools.pr = {"isDraft": True}
        run = self.engine.start("r", "conflict-7", self.repo, "main", load("fix-conflict"), self.source, pr=pushes.dropping.PR, fixing=True, resolving=True)
        self.tools.fork = run.base_tip
        self.fix()
        git(self.work, "tag", "origin/workshop/7", "HEAD")
        (self.engine.store.files(run) / "fix-conflict.md").write_text("Merged.\n\nVERDICT: FIXED\n")
        self.tools.statuses[run.agent] = "idle"
        run = self.engine.advance(run)
        self.assertEqual(self.on_origin(), self.head(), run.reason)


for name in [name for name in dir(pushes.OnRealGit) if name.startswith("test_")]:
    setattr(ConflictFix, name, None)
