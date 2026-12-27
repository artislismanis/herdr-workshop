import isolation  # noqa: F401
import re
import unittest
from pathlib import Path

from workshop.__main__ import COMMANDS

DOCS = Path(__file__).resolve().parents[3] / "docs"
PAGE = (DOCS / "tutorials/getting-started.md").read_text(encoding="utf-8")
FENCE = re.compile(r"^ *(`{3,}|~{3,})[^\n]*\n(.*?)^ *\1", re.MULTILINE | re.DOTALL)
SPAN = re.compile(r"(`+)(.+?)\1", re.DOTALL)
INDENTED = re.compile(r"^(?: {4}| {0,3}\t).*", re.MULTILINE)
CALL = re.compile(r"(?<![\w./-])workshop(?![\w./-])[ \t]*(\S*)")


def commands(text):
    """The word after each `workshop` in a code block or in backticks, empty where there is none."""
    rest = FENCE.sub("", text)
    code = [block for _, block in FENCE.findall(text)] + [span for _, span in SPAN.findall(rest)] + INDENTED.findall(SPAN.sub("", rest))
    return [word for part in code for word in CALL.findall(part)]


def steps(text):
    """The text of each numbered step, up to the next heading."""
    return re.findall(r"^## \d+\. (.*?)(?=^## |\Z)", text, re.MULTILINE | re.DOTALL)


class Tutorial(unittest.TestCase):
    def test_the_page_is_a_tutorial(self):
        self.assertRegex(PAGE, r"\A---\ntype: Tutorial\n")

    def test_each_step_has_its_command_in_order(self):
        wanted = ["workshop doctor\n", "gh label create size-s\ngh label create risk-low\n", "gh issue create ", "workshop start <repo> <issue number>\n", "workshop open-board\n"]
        found = steps(PAGE)
        self.assertEqual(len(found), len(wanted) + 1)
        for step, command in zip(found, wanted, strict=False):
            self.assertIn(f"```bash\n{command}", step)
        self.assertIn("--label size-s --label risk-low", found[2])

    def test_the_last_step_reviews_the_draft_and_leaves_it_a_draft(self):
        last = steps(PAGE)[-1]
        self.assertTrue(last.startswith("Review the draft\n"))
        self.assertIn("leave the PR as a draft", last)

    def test_each_step_says_what_you_see(self):
        for step in steps(PAGE):
            with self.subTest(step=step.splitlines()[0]):
                self.assertEqual(len(re.findall(r"^You see ", step, re.MULTILINE)), 1)

    def test_the_wait_for_ci_has_its_command(self):
        self.assertIn("```bash\nworkshop advance\n```", steps(PAGE)[4])

    def test_each_workshop_command_is_real(self):
        found = commands(PAGE)
        self.assertTrue({"doctor", "start", "open-board", "advance"} <= set(found))
        self.assertEqual([word for word in found if word not in COMMANDS], [])

    def test_a_command_it_cannot_read_is_found_and_prose_is_not(self):
        self.assertEqual(commands("Open workshop now, in `~/x/workshop` or `workshop/42`."), [])
        self.assertEqual(commands("Run `workshop`, `workshop --json list` or ``workshop nope``."), ["", "--json", "nope"])
        self.assertEqual(commands("```bash\ncd x && workshop start a 1\nworkshop\n```\n\n~~~\nworkshop tick\n~~~\n"), ["start", "", "tick"])

    def test_an_indented_line_is_read_once_with_tabs_or_backticks(self):
        self.assertEqual(commands("Run this:\n\n\tworkshop nope\n"), ["nope"])
        self.assertEqual(commands("- Look:\n    - Run `workshop list`.\n"), ["list"])

    def test_tutorials_come_first_in_the_docs(self):
        index = (DOCS / "index.md").read_text(encoding="utf-8")
        self.assertEqual(re.findall(r"^# (.+)$", index, re.MULTILINE)[0], "Tutorials")
        description = re.search(r"^description: (.+)$", index, re.MULTILINE)[1]
        self.assertIn("workshop", description)
        self.assertNotIn("workbench", description)


if __name__ == "__main__":
    unittest.main()
