"""`whole_repo`: the list of tests that read the whole repo, the text the builder gets and what `qa` runs."""

import isolation  # noqa: F401
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from test_test_minutes import Case
from workshop.engine import Engine
from workshop.engine_base import OWN_TESTS, WHOLE_REPO, own_tests
from workshop.launch import bad_commands
from workshop.pipeline import load
from workshop.store import Store
from fakes import FakeThrottle

ROOT = Path(__file__).resolve().parents[3]
FOLDER = "plugins/workshop/tests/"
WHOLE = f"uvx pytest @{FOLDER}whole_repo.txt"
TOUCHED = {"tests/*.bats": "bats {files}"}


def faults(text, root):
    """Each line that would have pytest run something else than the test files the list names."""
    lines = text.splitlines()
    found = [] if lines else ["the list is empty"]
    for number, line in enumerate(lines, 1):
        if not line.strip():
            found.append(f"line {number} is blank")
        elif not line.startswith(FOLDER) or ".." in Path(line).parts:
            found.append(f"`{line}` is outside {FOLDER}")
        elif not (root / line).is_file():
            found.append(f"`{line}` is not a file")
    return found + [f"`{line}` is listed twice" for line in sorted(set(lines)) if line.strip() and lines.count(line) > 1]


class Listed(unittest.TestCase):
    def test_the_list_names_only_test_files_that_are_there(self):
        self.assertEqual(faults((ROOT / FOLDER / "whole_repo.txt").read_text(encoding="utf-8"), ROOT), [])

    def test_each_way_the_list_goes_wrong_is_named(self):
        root = Path(tempfile.mkdtemp())
        (root / FOLDER / "deep").mkdir(parents=True)
        (root / FOLDER / "test_a.py").write_text("", encoding="utf-8")
        (root / "test_out.py").write_text("", encoding="utf-8")
        good = f"{FOLDER}test_a.py\n"
        self.assertEqual(faults(good, root), [])
        for text, said in (
            (good + f"{FOLDER}test_gone.py\n", f"`{FOLDER}test_gone.py` is not a file"),
            (good + f"{FOLDER}deep\n", f"`{FOLDER}deep` is not a file"),
            (good + f"{FOLDER}\n", f"`{FOLDER}` is not a file"),
            ("", "the list is empty"),
            (good + "\n", "line 2 is blank"),
            ("  \n" + good, "line 1 is blank"),
            (good + good, f"`{FOLDER}test_a.py` is listed twice"),
            (good + "test_out.py\n", f"`test_out.py` is outside {FOLDER}"),
            (good + f"{FOLDER}../../../test_out.py\n", f"`{FOLDER}../../../test_out.py` is outside {FOLDER}"),
        ):
            with self.subTest(text=text):
                self.assertEqual(faults(text, root), [said])


class Config(unittest.TestCase):
    def check(self, whole_repo, **commands):
        return bad_commands({"repos": {"r": {"commands": {"whole_repo": whole_repo} | commands}}})

    def test_a_bad_setting_is_named_at_startup(self):
        self.assertEqual(self.check(WHOLE, qa="lint"), "")
        for bad in ("", "  ", [WHOLE], {"a": WHOLE}, 1, True):
            self.assertIn("repos.r.commands.whole_repo ", self.check(bad, qa="lint"), bad)
        self.assertIn("repos.r.commands.whole_repo needs a qa command", self.check(WHOLE))


class Builder(Case):
    def setUp(self):
        super().setUp()
        self.commands["whole_repo"] = WHOLE
        self.block = f"\n\n{WHOLE_REPO}\n\n- `{WHOLE}`"

    def test_the_builder_is_told_to_run_the_command_before_it_ends(self):
        text = self.sent(self.engine.advance(self.at("build")), "build")
        self.assertIn(self.block, text)
        for said in ("Before you end a turn in which you changed files", "It is no full suite", "outlast the time limit of one Bash call"):
            self.assertIn(said, text)

    def test_each_send_back_to_the_builder_holds_the_command(self):
        for sender, prompt in (("qa", "fix-qa.md"), ("proof", "fix-proof.md"), ("ai-review", "fix.md"), ("security", "fix.md")):
            with self.subTest(sender=sender):
                run = self.at("build", restart=True)
                run.next_prompt, run.sender = prompt, sender
                self.assertIn(self.block, self.sent(self.engine.advance(run), "build"))

    def test_without_the_setting_the_text_is_as_before(self):
        with_it = self.sent(self.engine.advance(self.at("build")), "build")
        del self.commands["whole_repo"]
        without = self.sent(self.engine.advance(self.at("build", restart=True)), "build")
        self.assertEqual(with_it.replace(self.block, ""), without)
        self.assertEqual(own_tests({}), OWN_TESTS)
        self.assertEqual(own_tests({"qa": "lint"}), OWN_TESTS)


class Qa(Case):
    def setUp(self):
        super().setUp()
        self.tools.listed = lambda work, pattern: ["tests/a.bats"]
        self.tools.touched_files = ["tests/a.bats"]

    def ran(self, commands):
        self.commands = commands
        self.engine.advance(self.at("qa", restart=True))
        return self.tools.commands[-1]

    def test_qa_runs_its_own_commands_then_the_whole_repo_one_then_the_touched_ones(self):
        for qa, own in (("lint", ["lint"]), (["lint", "unit"], ["lint", "unit"])):
            with self.subTest(qa=qa):
                self.assertEqual(self.ran({"qa": qa, "whole_repo": WHOLE}), [*own, WHOLE])
                *first, note, touched = self.ran({"qa": qa, "whole_repo": WHOLE, "touched": TOUCHED})
                self.assertEqual((first, touched), ([*own, WHOLE], "bats tests/a.bats"))
                self.assertTrue(note.startswith("# 1 changed test file"), note)

    def test_a_command_qa_already_holds_runs_once(self):
        self.assertEqual(self.ran({"qa": WHOLE, "whole_repo": WHOLE}), [WHOLE])
        self.assertEqual(self.ran({"qa": ["lint", WHOLE, "unit"], "whole_repo": WHOLE}), ["lint", WHOLE, "unit"])

    def test_without_the_setting_the_commands_are_as_before(self):
        self.assertEqual(self.ran({"qa": "lint"}), "lint")
        self.assertEqual(self.ran({"qa": ["lint", "unit"]}), ["lint", "unit"])
        first, _, touched = self.ran({"qa": "lint", "touched": TOUCHED})
        self.assertEqual((first, touched), ("lint", "bats tests/a.bats"))

    def test_the_line_for_full_suites_is_taken_only_without_touched(self):
        for more, lined in (({}, True), ({"touched": TOUCHED}, False)):
            with self.subTest(more=more):
                with mock.patch.object(self.tools, "start_command", wraps=self.tools.start_command) as started:
                    self.ran({"qa": "lint", "whole_repo": WHOLE} | more)
                self.assertEqual(started.call_args.kwargs["full"], lined)

    def test_a_run_saved_before_the_setting_came_in_goes_on_as_before(self):
        self.commands = {"qa": "lint"}
        self.engine.store.save(self.at("build"))
        later = Engine(self.tools, Store(self.root / "state"), lambda run: self.source, FakeThrottle(), clock=lambda: self.now)
        run = later.store.load("r", "1")
        sent = self.sent(later.advance(run), "build")
        self.assertIn(OWN_TESTS, sent)
        self.assertNotIn(WHOLE_REPO, sent)
        run = later.store.load("r", "1")
        run.step, run.phase = run.index_of("qa"), ""
        later.advance(run)
        self.assertEqual(self.tools.commands[-1], "lint")


if __name__ == "__main__":
    unittest.main()
