"""Where `keep` puts the words, and that it says so only once a file holds them."""

import isolation  # noqa: F401
import itertools
import os
import random
import shutil
import unittest
from pathlib import Path
from unittest import mock

from fakes import Case  # noqa: E402
from workshop import learn, operator  # noqa: E402
from workshop.__main__ import keep  # noqa: E402
from workshop.pipeline import workflow_files  # noqa: E402
from workshop.shell import ToolError  # noqa: E402

# Pieces that could upset the file: headings, bullets, line breaks and the section's own name.
PIECES = ("go", "left", " ", "\n", "\n\n", "\t", "## ", "# ", "- ", "* ", "  ", learn.DECISIONS, "`x`", "é", "Ask:")


def any_words(chance):
    return "w" + "".join(chance.choice(PIECES) for _ in range(chance.randrange(12)))


class Places(Case):
    def setUp(self):
        super().setUp()
        self.run_ = self.start()
        self.repos = self.root / "repos"
        patch = mock.patch.dict(os.environ, {"WORKSHOP_REPOS": str(self.repos), "WORKSHOP_PROMPTS": str(self.root / "shared" / "prompts")})
        patch.start()
        self.addCleanup(patch.stop)
        self.own = self.repos / "repo" / "workflow.md"
        self.in_repo = Path(self.run_.repo_path) / ".workshop" / "workflow.md"
        self.shared = self.root / "shared" / "workflow.md"

    def keep(self, words, asked="Ask: Which way?"):
        with mock.patch.object(operator, "unsettled", return_value=asked):
            return keep(self.engine, self.run_, words)

    def reset(self, *present):
        for folder in (self.repos, self.in_repo.parent, self.shared.parent):
            shutil.rmtree(folder, ignore_errors=True)
        for file in present:
            file.parent.mkdir(parents=True, exist_ok=True)
            file.write_text("# Mine\n", encoding="utf-8")

    def read_back(self):
        return " ".join(learn.standing(workflow_files(Path(self.run_.repo_path), self.run_.repo)).split())

    def kept_events(self):
        return sum(e["type"] == "decision_kept" for e in self.engine.store.history())

    def files(self):
        return {file for file in (self.own, self.in_repo, self.shared) if file.is_file()}

    def changed(self, present):
        return [file for file in present if file.read_text(encoding="utf-8") != "# Mine\n"]

    def test_with_no_file_it_makes_the_repos_own(self):
        self.reset()
        self.assertEqual(self.keep("go left"), "Kept as a standing decision for repo.")
        self.assertEqual(self.files(), {self.own})
        self.assertIn("- Which way? go left", self.read_back())

    def test_an_existing_file_gets_the_words_and_no_other_is_made(self):
        chance = random.Random(1483)
        order = (self.own, self.in_repo, self.shared)  # the first that exists gets the words
        sets = [present for size in (1, 2, 3) for present in itertools.combinations(order, size)]
        for present in sets * 20:
            words = any_words(chance)
            with self.subTest(present=present, words=words):
                self.reset(*present)
                self.keep(words)
                self.assertEqual(self.files(), set(present))
                self.assertEqual(self.changed(present), [present[0]])

    def test_round_trip_of_the_words(self):
        chance = random.Random(1480)
        for trial in range(200):
            words = any_words(chance)
            with self.subTest(words=words):
                self.reset(*chance.sample((self.own, self.in_repo, self.shared), chance.randrange(3)))
                self.keep(words)
                self.assertIn(" ".join(f"Which way? {words}".split()), self.read_back())

    def test_it_says_kept_and_logs_it_only_where_a_file_holds_the_words(self):
        chance = random.Random(1481)
        for trial in range(150):
            self.reset(*chance.sample((self.own, self.shared), chance.randrange(2)))
            blocked = chance.random() < 0.3
            if blocked:
                shutil.rmtree(self.repos, ignore_errors=True)
                shutil.rmtree(self.shared.parent, ignore_errors=True)
                self.repos.write_text("a file, so no folder goes here", encoding="utf-8")
            words = f"w{trial}" + chance.choice(("", " ghp_" + "a1B2c3D4e5F6" * 3, "\U000e004d", "\x1b[31m"))
            asked = chance.choice(("Ask: Which way?", "Which way?", "\nnothing to file under", "Ask: Which\u200b way?"))
            before = self.kept_events()
            with self.subTest(words=words, asked=asked, blocked=blocked):
                try:
                    said = self.keep(words, asked)
                except ToolError:
                    said = ""
                held = f"w{trial}" in self.read_back()
                self.assertEqual((bool(said), self.kept_events() - before), (held, int(held)))
            if blocked:
                self.repos.unlink()

    def test_a_refused_line_leaves_no_file_or_folder(self):
        chance = random.Random(1482)
        bad = ("ghp_" + "a1B2c3D4e5F6" * 3, "\U000e004d", "\u200b", "\x1b", "\r")
        for trial in range(50):
            words = f"go {chance.choice(bad)} on {trial}"
            present = chance.sample((self.own, self.in_repo, self.shared), chance.randrange(4))
            with self.subTest(words=words, present=present):
                self.reset(*present)
                with self.assertRaises(ToolError):
                    self.keep(words)
                self.assertEqual((self.files(), self.changed(present)), (set(present), []))
                self.assertEqual(self.repos.exists(), self.own in present)
                self.assertEqual(self.kept_events(), 0)

    def test_a_failed_write_names_the_path_and_logs_nothing(self):
        self.reset()
        self.repos.write_text("a file", encoding="utf-8")
        with self.assertRaisesRegex(ToolError, f"Nothing was saved, as {self.own} couldn't be written"):
            self.keep("go left")
        self.assertEqual(self.kept_events(), 0)

    def test_a_file_that_isnt_text_is_a_plain_error(self):
        self.reset(self.own)
        self.own.write_bytes(b"\xff\xfe")
        with self.assertRaisesRegex(ToolError, "Nothing was saved"):
            self.keep("go left")
        self.assertEqual(self.kept_events(), 0)

    def test_no_ask_line_says_nothing_was_saved(self):
        self.reset(self.own)
        with self.assertRaisesRegex(ToolError, "nothing was saved"):
            self.keep("go left", "\nno ask here")
        self.assertEqual((self.own.read_text(encoding="utf-8"), self.kept_events()), ("# Mine\n", 0))


if __name__ == "__main__":
    unittest.main()
