import isolation  # noqa: F401
import random
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from workshop import stats  # noqa: E402
from workshop.features import plan_check  # noqa: E402
from workshop.shell import ToolError  # noqa: E402
from fakes import Case  # noqa: E402
import test_properties  # noqa: E402

BEFORE = {
    "a.py": "import os\n\n\nclass Store:\n    size = 1\n\n    def event(self):\n        return 1\n\n\ndef gone():\n    return 2\n\n\nEVENTS = {\n    \"one\": 1,\n    \"two\": 2,\n}\n",
    "docs.md": "## Answering\n\nYes.\n\n```\n# not a heading\n```\n\n## Answering\n\nNo.\n",
    "run.sh": "#!/bin/sh\ngreet() {\n  echo hi\n}\n",
    "blob.bin": "\0one",
    "quiet.py": "import os\n\n# why\n\n\ndef one():\n    return os\n",
    "loose.py": "def one():\n    return 1\n\n\nprint(one())\n",
    "data.yaml": "a: 1\n",
    "conf.toml": "source = 1\n",
    "old.py": "x = 1\n",
}
AFTER = {
    "a.py": "import os\n\n\nclass Store:\n    size = 2\n\n    def event(self):\n        return 3\n\n    def added(self):\n        pass\n\n\nEVENTS = {\n    \"one\": 1,\n    \"two\": 3,\n}\n",
    "docs.md": "## Answering\n\nYes.\n\n```\n# never a heading\n```\n\n## Answering\n\nNever.\n",
    "run.sh": "#!/bin/sh\ngreet() {\n  echo bye\n}\n",
    "blob.bin": "\0two",
    "quiet.py": "import os\nimport re\n\n# why not\n\n\n\ndef one():\n    return os\n",
    "loose.py": "def one():\n    return 1\n\n\nprint(one(), 2)\n",
    "data.yaml": "a: 2\n",
    "conf.toml": "source = 2\n",
    "new.py": "def made():\n    pass\n",
}
CHANGED = [
    "a.py#EVENTS.two", "a.py#Store", "a.py#Store.event", "a.py#gone",
    "blob.bin", "conf.toml", "data.yaml", "docs.md#answering", "docs.md#answering-1", "loose.py", "new.py", "old.py", "run.sh#greet",
]


def repo(work, before, after):
    """A repo at `work` whose branch turns `before` into `after`, with `origin/main` at the start."""
    def git(*args):
        subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.com", *args], cwd=work, check=True, capture_output=True)

    work.mkdir(parents=True, exist_ok=True)
    git("init", "-q")
    for files in (before, after):
        for path in {*before, *after} - {*files}:
            (work / path).unlink(missing_ok=True)
        for path, text in files.items():
            (work / path).write_text(text, encoding="utf-8")
        git("add", "-A")
        git("commit", "-qm", "x", "--allow-empty")
        if files is before:
            git("update-ref", "refs/remotes/origin/main", "HEAD")


class Headings(unittest.TestCase):
    def test_a_long_heading_is_read_fast(self):
        started = time.monotonic()
        [(_, _, name)] = plan_check.sections([f"## a{' ' * 30_000}b"])
        self.assertLess(time.monotonic() - started, 1)
        self.assertEqual(name, f"a{'-' * 30_000}b")

    def test_a_heading_of_open_brackets_is_read_fast(self):
        started = time.monotonic()
        plan_check.sections([f"## {'[' * 30_000}"])
        self.assertLess(time.monotonic() - started, 1)

    def test_closing_marks_are_left_off(self):
        self.assertEqual([name for *_, name in plan_check.sections(["## foo ##", "## bar#", "## ##"])], ["foo", "bar", ""])


class Changed(unittest.TestCase):
    def test_each_kind_of_file_gives_the_parts_it_changed(self):
        with tempfile.TemporaryDirectory() as folder:
            repo(Path(folder), BEFORE, AFTER)
            self.assertEqual(plan_check.changed(Path(folder), "main"), CHANGED)


    def test_imports_comments_and_blank_lines_outside_a_name_change_no_part(self):
        for path, before, after in (
            ("a.py", "import os\n\nx = 1\n", "import os\nimport re\n\n# why\n\nx = 1\n"),
            ("a.sh", "#!/bin/sh\n# why\nsource a.sh\n", "#!/bin/sh\n# why not\n\n. \"$HOME/b.sh\"  # b\n"),
            ("a.sh", "echo hi # don't\n# why\n", "echo hi # don't\n# why not\n"),
        ):
            with self.subTest(path=path):
                self.assertEqual(self.changed(path, before, after), [])

    def test_a_line_that_only_looks_like_a_comment_or_import_is_kept(self):
        for path, code in (
            ("a.py", "#!/usr/bin/env python{0}\n"),
            ("a.sh", "#!/bin/{0}sh\n"),
            ("a.py", 'print("""\n# {0}\n""")\n'),
            ("a.sh", "cat <<-'END-1'\n# {0}\nEND-1\n"),
            ("a.sh", "source a.sh && run {0}\n"),
            ("a.sh", "x='\\n# {0}\\n'\n"),
            ("a.js", "// {0}\n"),
        ):
            with self.subTest(code=code):
                self.assertEqual(self.changed(path, code.format(1), code.format(2)), [path])

    def test_a_plain_shell_file_names_its_functions(self):
        code = "# it's\none() {{ echo {0}; }}\ntwo() {{\n  x=\"$(pwd)\" y=${{#x}} # don't {0}\n}}\n"
        self.assertEqual(self.changed("a.sh", code.format(1), code.format(2)), ["a.sh#one", "a.sh#two"])

    def test_a_shell_file_that_is_not_plain_gives_only_its_path(self):
        for hard in (
            "cat <<<x", "x=$'a'", "echo 'a\nb'", 'x="$(f "a")"', "x=$( (f) )", "x=$(\nf\n)", "echo a \\\nb", "echo a\\ #b",
            "x=`f`", ":;#a", ":&#a", ":|#a", "(#a\n)", "g() {\n  :\n} >&2", "g() { :; } # why", "g() (\n  :\n)", "g() {\n  h() {\n    :\n  }\n}",
        ):
            code = f"f() {{{{\n  echo {{0}}\n}}}}\n{hard.replace('{', '{{').replace('}', '}}')}\n"
            with self.subTest(hard=hard):
                self.assertEqual(self.changed("a.sh", code.format(1), code.format(2)), ["a.sh"])

    def test_a_shell_file_hard_on_one_side_gives_only_its_path(self):
        plain, hard = "f() {\n  echo 1\n}\n", "f() {\n  cat <<A\nA\n}\n"
        for before, after in ((plain, hard), (hard, plain), (f"# a\n{hard}", f"# b\n{hard}")):
            with self.subTest(before=before, after=after):
                self.assertEqual(self.changed("a.sh", before, after), ["a.sh"])

    def test_a_new_field_method_or_row_is_marked_and_any_other_change_there_is_not(self):
        code = "class Run:\n    a: int = 0\n    b = c = 1\n\n    def f(self):\n        return 1\n\n\nROWS = {\n    \"x\": 1,\n    \"y\": 2,\n}\n\n\ndef g():\n    class Local:\n        a = 1\n"
        for old, new, found in (
            ("    a: int = 0\n", "    a: int = 0\n    d: str = \"\"  # why\n    e = {\n        \"k\": 1,\n    }\n", ["a.py#Run.d+", "a.py#Run.e+"]),
            ("    a: int = 0\n", "    a: int = 1\n    d: int = 0\n", ["a.py#Run", "a.py#Run.d+"]),
            ("    a: int = 0\n", "    d: int = 0\n", ["a.py#Run", "a.py#Run.d+"]),
            ("    a: int = 0\n", "", ["a.py#Run"]),
            ("    a: int = 0\n", "    a: int = 0\n    c: int = 0\n", ["a.py#Run"]),
            ("    a: int = 0\n", "    a: int = 0\n    f = 1\n", ["a.py#Run"]),
            ("    a: int = 0\n", "    a: int = 0\n    d = a = 1\n", ["a.py#Run"]),
            ("    a: int = 0\n", "    a: int = 0\n    d = 1; a = 2\n", ["a.py#Run"]),
            ("    a: int = 0\n", "    a: int = 0\n    # why\n    d: int = 0\n", ["a.py#Run", "a.py#Run.d+"]),
            ("    def f(self):\n", "    def d(self):\n        return 2\n\n    def f(self):\n", ["a.py#Run.d+"]),
            ("    def f(self):\n", "    @cached\n    async def d(self):\n        def inner():\n            return 2\n\n        class Local:\n            def g(self):\n                pass\n\n        return inner\n\n    def f(self):\n", ["a.py#Run.d+"]),
            ("    def f(self):\n", "    # why\n    def d(self):\n        return 2\n\n    def f(self):\n", ["a.py#Run", "a.py#Run.d+"]),
            ("    def f(self):\n", "    def d(self):\n", ["a.py#Run", "a.py#Run.f"]),
            ("        return 1\n", "        def inner():\n            return 2\n\n        return inner\n", ["a.py#Run.f", "a.py#Run.f.inner"]),
            ("    b = c = 1\n", "    def b(self):\n        return 2\n", ["a.py#Run", "a.py#Run.b"]),
            ("def g():\n", "def h():\n    return 2\n\n\ndef g():\n", ["a.py#h"]),
            ("    \"y\": 2,\n", "    \"y\": 2,\n    \"z-1\": 3,\n", ["a.py#ROWS.z-1+"]),
            ("    \"y\": 2,\n", "    \"y\": 3,\n    \"z\": 3,\n", ["a.py#ROWS.y", "a.py#ROWS.z+"]),
            ("    \"y\": 2,\n", "", ["a.py#ROWS.y"]),
            ("        a = 1\n", "        a = 1\n        d = 1\n", ["a.py#g.Local"]),
        ):
            with self.subTest(old=old, new=new):
                self.assertEqual(self.changed("a.py", code, code.replace(old, new)), found)

    def test_a_new_method_counts_as_its_class_unless_the_rest_of_a_top_level_class_is_the_same(self):
        old, new = "    def old(self):\n        a()\n", "\n    def new(self):\n        b()\n"
        run, both = f"class Run:\n{old}", ["a.py#Run", "a.py#Run.old"]
        nested = "class Run:\n    class Old:\n        def old(self):\n            a()\n"
        for before, after, found in (
            (run, run + new, ["a.py#Run.new+"]),
            (run, f"{run}{new}\n    size = 1\n{new.replace('new', 'more')}", ["a.py#Run.more+", "a.py#Run.new+", "a.py#Run.size+"]),
            (run, run.replace("a()", "c()") + new, both),
            (run, run.replace("    def", "    @cached\n    def") + new, both),
            (f"@cached\n{run}", run + new, ["a.py#Run"]),
            (f"{run}\n    def last(self):\n        c()\n", f"class Run:\n    def last(self):\n        c()\n\n{old}{new}", ["a.py#Run", "a.py#Run.last"]),
            (nested, f"{nested}\n        def new(self):\n            b()\n", ["a.py#Run.Old"]),
            ("if x:\n    class Run:\n        def old(self):\n            a()\n", "if x:\n    class Run:\n        def old(self):\n            a()\n\n        def new(self):\n            b()\n", ["a.py#Run"]),
        ):
            with self.subTest(after=after):
                self.assertEqual(self.changed("a.py", before, after), found)

    def test_a_new_class_or_dict_is_named_whole(self):
        self.assertEqual(self.changed("a.py", "x = 1\n", "x = 1\n\n\nclass Run:\n    a = 1\n\n\nROWS = {\n    \"x\": 1,\n}\n"), ["a.py#ROWS", "a.py#ROWS.x", "a.py#Run"])

    def changed(self, path, before, after):
        with tempfile.TemporaryDirectory() as folder:
            repo(Path(folder), {path: before}, {path: after})
            return plan_check.changed(Path(folder), "main")


class Opening(Case):
    def opened(self, planned, before=None, after=None):
        run = self.finish_agent(self.start(), "ws-fd420d-de-1", "tasks", "VERDICT: READY\n")
        run.files_planned = planned
        if after:
            repo(Path(run.worktree), before, after)
        run = self.finish_agent(run, run.step_agent, "build")
        return self.finish_agent(run, "ws-fd420d-de-1-ai-review-1", "ai-review", "VERDICT: PASS\n")

    def logged(self, kind="plan_checked"):
        return [e for e in self.engine.store.history() if e.get("held_as", e["type"]) == kind]

    def test_the_pr_logs_the_plan_against_the_change_once_through_rework(self):
        code = "def one():\n    return {0}\n\n\ndef two():\n    return 0\n\n\ndef three():\n    return {0}\n"
        run = self.opened(["a.py#one", "a.py#two"], {"a.py": code.format(1)}, {"a.py": code.format(2)})
        run.step, run.phase = next(n for n, step in enumerate(run.pipeline["steps"]) if step["id"] == "open-pr"), ""
        self.engine._draft_pr(run)
        [found] = self.logged()
        self.assertEqual((found["missed"], found["unused"], found["until"]), (["a.py#three"], ["a.py#two"], "pr"))

    def test_a_name_in_a_file_with_no_parts_holds_the_change_to_it(self):
        self.opened(["a.js#x"], {"a.js": "x = 1\n"}, {"a.js": "x = 2\n"})
        [found] = self.logged()
        self.assertEqual((found["missed"], found["unused"]), ([], []))

    def test_a_file_too_long_to_parse_never_stops_the_pr(self):
        code = "if a:\n    pass\n" + "elif a:\n    pass\n" * 6000
        self.assertEqual(self.opened([], {"a.py": code}, {"a.py": code + "x = 1\n"}).stands, "finished")

    def test_a_reader_out_of_memory_is_logged(self):
        def full(work, base):
            raise MemoryError

        self.tools.changed_parts = full
        run = self.opened(["a.py"])
        self.assertEqual(run.stands, "finished")
        self.assertIn("MemoryError", self.logged("check_failed")[0]["reason"])

    def test_a_run_with_no_list_misses_all_it_changed(self):
        self.opened([], {"a.py": "x = 1\n"}, {"a.py": "x = 2\n"})
        [found] = self.logged()
        self.assertEqual((found["planned"], found["changed"], found["missed"]), ([], ["a.py#x"], ["a.py#x"]))

    def test_a_diff_that_cant_be_read_never_stops_the_pr(self):
        def unread(work, base):
            raise ToolError("git merge-base failed")

        self.tools.changed_parts = unread
        run = self.opened(["a.py"])
        self.assertEqual((run.stands, self.logged()), ("finished", []))
        self.assertTrue(any(e["reason"].startswith("plan check: ") for e in self.logged("check_failed")))


def at(minute):
    return f"2026-12-22T10:{minute:02d}:00Z"


def event(minute, kind, key, **fields):
    return {"at": at(minute), "type": kind, "repo": "a", "key": key, **fields}


def pair(n, planned=("x.py#one", "x.py#two"), missed=((), ()), until="pr", second=1, conflict=True, merged=20, changed=("x.py#one", "x.py#two")):
    """Two runs of one repo, of which the second needs a conflict fix on PR `n` once the first has merged."""
    ours, theirs = f"B-{n}", f"A-{n}"
    found = []
    for i, (key, start) in enumerate(((theirs, 0), (ours, second))):
        found += [
            event(start, "claimed", key),
            event(start, "step", key, step="build", state="running"),
            event(start + 10, "plan_checked", key, planned=[planned[i]], changed=[changed[i]], missed=list(missed[i]), unused=[], until=until),
            event(start + 10, "step", key, step="open-pr", state="done", pr=f"https://x/pull/{n * 10 + i}"),
        ]
    found += [event(merged, "merged", theirs, merged_at=None)]
    fix = [event(30, "claimed", f"conflict-{n * 10 + 1}"), event(40, "claimed", f"conflict-{n * 10 + 1}")]
    # each pair in its own repo, so one pair's runs can't clash with another's
    return [e | {"repo": f"repo{n}"} for e in found + (fix if conflict else [])]


class Clashes(unittest.TestCase):
    def test_only_two_built_at_once_on_plans_that_shared_nothing_count(self):
        log = [
            *pair(1),
            *pair(2, missed=(("x.py#three",), ())),
            *pair(3, conflict=False),
            *pair(4, planned=("x.py#one", "x.py#one")),
            *pair(5, changed=("x.py#one", "y.py#two")),
            *pair(6, second=15),
            *pair(7, merged=50),
            *pair(8, second=15, until="merge"),
            *(e | {"repo": "other"} if e["key"] == "A-9" else e for e in pair(9)),
        ]
        self.assertEqual(stats.stats_data(log)["clashes"], {"total": 3, "wrong_list": 1})
        self.assertIn("Clashes the file hold let through: 3, 1 of them from a wrong list", stats.stats(log))


def moved(minute, kind, key, **fields):
    """An event with the fields the rest of `stats` reads."""
    return event(minute, kind, key, **{"step": "build", "state": "running"} | fields)


class FileWaits(unittest.TestCase):
    def counted(self, *events):
        return stats.stats_data(list(events))["file_waits"]

    def figures(self, waits, hours, by_hand, still_open):
        return {"waits": waits, "hours": hours, "by_hand": by_hand, "open": still_open}

    def test_the_line_and_the_data_give_the_same_figures(self):
        log = [
            moved(0, "files_held", "A-1", reason="one"),
            moved(6, "files_held", "A-1", reason="two"),
            moved(30, "intervened", "A-1", what="override"),
            moved(31, "files_held", "A-1", reason="three"),
            moved(49, "step", "A-1", step="build", state="running"),
            moved(50, "files_held", "A-2", reason="four"),
        ]
        self.assertEqual(self.counted(*log), self.figures(2 + 1, 0.8, 1, 1))
        self.assertIn("Waits on shared files: 3, 0.8 hours, 1 ended by hand, 1 still open", stats.stats(log))

    def test_two_reasons_are_one_wait_that_override_ends_by_hand(self):
        log = [moved(0, "files_held", "A-1"), moved(30, "files_held", "A-1"), moved(36, "intervened", "A-1", what="override"), moved(48, "step", "A-1")]
        self.assertEqual(self.counted(*log), self.figures(1, 0.6, 1, 0))

    def test_a_step_that_comes_first_ends_the_wait_on_its_own(self):
        log = [moved(0, "files_held", "A-1"), moved(30, "step", "A-1"), moved(36, "intervened", "A-1", what="override")]
        self.assertEqual(self.counted(*log), self.figures(1, 0.5, 0, 0))

    def test_a_later_hold_after_the_run_moved_on_is_a_new_wait(self):
        log = [moved(0, "files_held", "A-1"), moved(6, "step", "A-1"), moved(12, "files_held", "A-1"), moved(18, "step", "A-1")]
        self.assertEqual(self.counted(*log), self.figures(2, 0.2, 0, 0))

    def test_a_drop_or_a_restart_ends_the_wait_but_not_by_hand(self):
        for kind, fields in (("dropped", {}), ("intervened", {"what": "drop"}), ("claimed", {})):
            with self.subTest(kind=kind, **fields):
                self.assertEqual(self.counted(moved(0, "files_held", "A-1"), moved(30, kind, "A-1", **fields)), self.figures(1, 0.5, 0, 0))

    def test_a_stop_ends_the_wait_and_a_later_override_is_not_by_hand(self):
        for held_as in ("stop", "wait"):
            with self.subTest(held_as=held_as):
                log = [moved(0, "files_held", "A-1"), moved(30, "held", "A-1", held_as=held_as, reason="r"), moved(48, "intervened", "A-1", what="override")]
                self.assertEqual(self.counted(*log), self.figures(1, 0.5, 0, 0))

    def test_a_limit_leaves_the_wait_open(self):
        log = [moved(0, "files_held", "A-1"), moved(30, "held", "A-1", held_as="limit", reason="r")]
        self.assertEqual(self.counted(*log), self.figures(1, 0.0, 0, 1))

    def test_another_answer_or_another_run_leaves_the_wait_open(self):
        log = [moved(0, "files_held", "A-1"), moved(6, "intervened", "A-1", what="approve"), moved(12, "step", "A-2"), moved(18, "intervened", "A-2", what="override")]
        self.assertEqual(self.counted(*log), self.figures(1, 0.0, 0, 1))

    def test_an_override_with_no_open_wait_is_not_counted(self):
        log = [moved(0, "intervened", "A-1", what="override"), moved(6, "files_held", "A-2"), moved(12, "intervened", "A-1", what="override")]
        self.assertEqual(self.counted(*log), self.figures(1, 0.0, 0, 1))

    def test_a_log_with_no_hold_has_no_line(self):
        self.assertNotIn("Waits on shared files", stats.stats([moved(0, "intervened", "A-1", what="override")]))

    def made(self, chance):
        kinds = [("files_held", {}), ("step", {}), ("dropped", {}), ("claimed", {}), *(("held", {"held_as": held_as, "reason": ""}) for held_as in ("stop", "wait", "limit")), *(("intervened", {"what": what}) for what in ("override", "drop", "approve"))]
        picked = [chance.choice(kinds) for _ in range(chance.randrange(30))]
        return [moved(minute, kind, chance.choice(("A-1", "A-2", "A-3")), **fields) for minute, (kind, fields) in enumerate(picked)]

    def test_no_more_waits_end_by_hand_than_there_are(self):
        chance = random.Random(1651)
        for _ in range(500):
            log = self.made(chance)
            found = plan_check.file_waits(log)
            self.assertLessEqual(found["by_hand"] + found["open"], found["waits"], log)

    def test_an_open_wait_adds_no_hours(self):
        chance = random.Random(1651)
        for _ in range(500):
            log = self.made(chance)
            before, after = plan_check.file_waits(log), plan_check.file_waits([*log, moved(59, "files_held", "B-1")])
            self.assertEqual(after, {**before, "waits": before["waits"] + 1, "open": before["open"] + 1}, log)


class PlanFiles(unittest.TestCase):
    texts = test_properties.Prompts.texts
    says = test_properties.Prompts.says

    def test_the_plan_lists_only_what_a_step_changes(self):
        self.says("tasks.md", "List a file or part only where a step changes it", "A file to read, to check or to leave alone stays off the line")
