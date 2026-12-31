"""Batched git reads give the same answers as single ones, on generated changes."""

import isolation  # noqa: F401
import os
import random
import re
import shutil
import time
import unittest
from unittest import mock

from test_pack import Repo, pack
from workshop.features import plan_check

WORDS = ("alpha", "beta", "gamma", "delta", "total", "ship", "stamp", "go", "$held", "café")
STEMS = ("a", "b b", 'c"c', "dé", "tests/test_e", "docs/f", "g")
SUFFIXES = (".py", ".sh", ".js", ".md")
CASES = 30


def code(chance, suffix):
    made = []
    for name in chance.sample(WORDS, chance.randint(1, 4)):
        called = chance.choice(WORDS)
        made.append({
            ".py": f"def {name.strip('$')}():\n    {called.strip('$')}()\n    return {chance.randint(0, 9)}\n\n\n",
            ".sh": f"{name.strip('$')}() {{\n  {called} {chance.randint(0, 9)}\n}}\n",
            ".js": f"function {name}() {{\n  {called}({chance.randint(0, 9)});\n}}\n",
            ".md": f"## {name}\n\n{called} {chance.randint(0, 9)}\n",
        }[suffix])
    return "".join(made)


def edited(chance, text):
    lines = text.split("\n")
    for _ in range(chance.randint(1, 4)):
        at = chance.randrange(len(lines))
        lines[at : at + chance.randint(0, 2)] = chance.choice(([], [f"    {chance.choice(WORDS)}()"], ["", "# why"]))
    return "\n".join(lines)


def old_grep_any(tree, words, pattern, *args, paths=(".",)):
    """The search as it was: every word in one pattern."""
    return tree.grep(*args, "-e", pattern.replace("{}", "|".join(map(re.escape, words))), paths=paths)


def old_changes(tree, since):
    """The changed lines as they were read: one `git diff` for each file."""
    said = tree.git("diff", "--name-status", "-z", "-M", "--no-ext-diff", since, tree.tree, "--", ".", *tree.skip).split("\0")[:-1]
    found, at = [], 0
    while at < len(said):
        status, path = said[at][0], said[at + 1]
        was, now, at = "" if status == "A" else path, "" if status == "D" else path, at + 2
        if status in "RC":
            now, at = said[at], at + 1
        diff = tree.git("diff", "-U0", "--no-ext-diff", "--no-textconv", f"{since}:{was}", f"{tree.tree}:{now}") if was and now else ""
        found.append(([], was, now, diff))
    return found


def old_changed(work, base):
    """`plan_check.changed` as it was, with one `git diff` and one read for each file."""
    tip = pack.Tree(work, "HEAD", (), time.monotonic() + 600)
    old = pack.Tree(work, tip.git("merge-base", f"origin/{base}", "HEAD").strip(), (), time.monotonic() + 600)
    said = tip.git("diff", "--raw", "-z", "-M", "--no-ext-diff", old.tree, tip.tree).split("\0")[:-1]
    found, at = set(), 0
    while at < len(said):
        head, path = said[at].split(), said[at + 1]
        status = head[-1][0]
        at += 2
        if status in "RC":
            found |= {path, said[at]}
            at += 1
        elif status != "M" or "160000" in head[1] or not path.lower().endswith(plan_check.NAMED):
            found.add(path)
        elif path.lower().endswith(plan_check.SHELL) and not all(plan_check.plain_shell(tree, path) for tree in (old, tip)):
            found.add(path)
        else:
            diff = tip.git("diff", "-U0", "--no-ext-diff", "--no-textconv", f"{old.tree}:{path}", f"{tip.tree}:{path}")
            if not pack.HUNK.search(diff):
                found.add(path)
            for tree, ranges, before in zip((old, tip), pack.changed_lines(diff), (plan_check.EMPTY, plan_check.python_module(old, path))):
                found |= plan_check.parts(tree, path, ranges, before)
    return sorted(found)


class Generated(Repo):
    def change(self, chance):
        """Commits a random change to random files, with `origin/main` before it."""
        shutil.rmtree(self.work)
        self.work.mkdir()
        self.git("init", "-q")
        files = {stem + suffix: code(chance, suffix) for stem in STEMS for suffix in chance.sample(SUFFIXES, chance.randint(0, 2))}
        self.base = self.commit(files or {"a.py": code(chance, ".py")})
        self.git("update-ref", "refs/remotes/origin/main", "HEAD")
        for path, text in files.items():
            file, how = self.work / path, chance.choice(("keep", "edit", "edit", "edit", "rename", "delete", "mode", "binary", "empty", "link"))
            if how == "edit":
                file.write_text(edited(chance, text))
            elif how == "rename":
                file.unlink()
                self.write({f"moved/{path}": chance.choice((text, edited(chance, text)))})
            elif how == "mode":
                os.chmod(file, 0o755)
            elif how in ("binary", "empty"):
                file.write_text("\0" if how == "binary" else "")
            elif how in ("delete", "link"):
                file.unlink()
                if how == "link":
                    file.symlink_to("elsewhere")
        self.commit({f"new{n}{suffix}": code(chance, suffix) for n, suffix in enumerate(chance.sample(SUFFIXES, chance.randint(0, 2)))})

    def test_the_pack_is_the_same_text(self):
        for seed in range(CASES):
            chance = random.Random(seed)
            self.change(chance)
            with mock.patch.object(pack, "SECONDS", 120):
                with mock.patch.object(pack.Tree, "changes", old_changes), mock.patch.object(pack.Tree, "grep_any", old_grep_any):
                    old = pack.build(self.work, self.base, "HEAD")
                with mock.patch.object(pack, "PATTERN", chance.randint(1, 30)):
                    self.assertEqual(old, pack.build(self.work, self.base, "HEAD"), f"seed {seed}")

    def test_the_plan_check_gives_the_same_list(self):
        for seed in range(CASES):
            self.change(random.Random(seed))
            with mock.patch.object(pack, "SECONDS", 120):
                self.assertEqual(old_changed(self.work, "main"), plan_check.changed(self.work, "main"), f"seed {seed}")

    def test_each_line_a_search_finds_counts_once(self):
        for seed in range(CASES):
            chance = random.Random(seed)
            lines = [" ".join(chance.choice((*WORDS, "x", "totals", "_go")) for _ in range(chance.randint(0, 5))) for _ in range(40)]
            tree = self.commit({"many.txt": "\n".join(lines) + "\n"})
            words = chance.sample(WORDS, chance.randint(1, len(WORDS)))
            whole = re.compile(rf"(?<![A-Za-z0-9_])(?:{'|'.join(map(re.escape, words))})(?![A-Za-z0-9_])")
            with mock.patch.object(pack, "PATTERN", chance.randint(1, 20)):
                found = pack.Tree(self.work, tree, (), time.monotonic() + 600).grep_words(words)
            expected = [str(number) for number, line in enumerate(lines, 1) if whole.search(line)]
            self.assertEqual(expected, sorted((number for path, number, _ in found if path == "many.txt"), key=int), f"seed {seed}")


if __name__ == "__main__":
    unittest.main()
