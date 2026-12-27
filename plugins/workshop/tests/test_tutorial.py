import isolation  # noqa: F401
import re
import unittest
from pathlib import Path

from workshop.__main__ import COMMANDS
from workshop.review import FENCE

DOCS = Path(__file__).resolve().parents[3] / "docs"
PAGE = (DOCS / "tutorials/getting-started.md").read_text(encoding="utf-8")
QUOTE = re.compile(r" {0,3}> ?")
ITEM = re.compile(r" {0,3}(?:[-+*]|\d{1,9}[.)])(?= |$)")
BREAKS_IN = re.compile(r" {0,3}(?:[-+*]|0*1[.)])(?= +\S)")  # the list items that can end a paragraph
ALONE = re.compile(r" {0,3}(?:#{1,6}(?: |$)|([-*_])(?: *\1){2,} *$)")  # a heading or a ruled line
UNDERLINE = re.compile(r" {0,3}(?:=+|-+) *$")
SPAN = re.compile(r"\\.|(`+)(?!`)(.+?)(?<!`)\1(?!`)|`+", re.DOTALL)  # the ends with no group skip escapes and lone backticks, so keep them
CALL = re.compile(r"(?<![\w./-])workshop(?![\w./-])[ \t]*(\S*)")


def blocks(text):
    """The code lines and the other blocks of a Markdown text, each line read past the quotes and list items around it."""
    code, prose, around, fence, paragraph, empty = [], [], [], "", False, False
    for line in text.expandtabs(4).splitlines():
        kept = 0
        for width in around:  # the indent of a list item, or 0 for a quote
            quote = None if width else QUOTE.match(line)
            if not (quote or width and (not line.strip() or line.startswith(" " * width))):
                break
            line = line[quote.end() if quote else width:]
            kept += 1
        if empty and not line.strip() and kept == len(around):
            kept -= 1
        empty = False
        if kept < len(around):
            fence = ""
        while not fence and not ALONE.match(line):
            start = QUOTE.match(line) or (BREAKS_IN if paragraph and kept == len(around) else ITEM).match(line)
            if not start:
                break
            line, width = line[start.end():], 0
            if ">" not in start[0]:
                pad = len(line) - len(line.lstrip())
                pad = pad if line.strip() and pad < 5 else 1
                line, width = line[pad:], start.end() + pad
            around[kept:], paragraph, empty = [width], False, width and not line.strip()
            kept += 1
        deep = line.startswith("    ")
        mark = None if deep else FENCE.match(line)
        if mark and mark[1][0] == "`" and "`" in mark[2]:
            mark = None
        if fence:
            if mark and mark[1].startswith(fence) and not mark[2].strip():
                fence = ""
            else:
                code.append(line)
        elif paragraph and line.strip() and not ALONE.match(line) and not mark:
            prose[-1] += f"\n{line}"
            paragraph = kept < len(around) or not UNDERLINE.match(line)
        else:
            del around[kept:]
            if mark:
                fence = mark[1]
            else:
                (code if deep else prose).append(line)
            paragraph = bool(line.strip()) and not (deep or fence or ALONE.match(line))
    return code, prose


def commands(text):
    """The word after each `workshop` in a code block or in backticks, empty where there is none."""
    code, prose = blocks(text)
    spans = [span for block in prose for _, span in SPAN.findall(block)]
    return [word for part in code + spans for word in CALL.findall(part)]


def unread(text):
    """The marks that `commands` can't read: raw HTML, link definitions and spaces such as a no-break space."""
    found = re.findall(r"[^\S \t\n]", text)
    for block in blocks(text)[1]:
        found += re.findall(r"(?m)\]:|^ *<[a-zA-Z/!?]", block) + re.findall(r"<[a-zA-Z/!?]", SPAN.sub("", block))
    return found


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
        self.assertEqual(unread(PAGE), [])

    def test_a_mark_it_cannot_read_is_found(self):
        for text in ("<!--\n\n    workshop nope\n-->\n", "See <a title='`'>`workshop nope`.\n", "[x]: /u`\n`workshop nope`\n", "\u00a0```\nOpen workshop now.\n"):
            with self.subTest(text=text):
                self.assertNotEqual(unread(text), [])
        self.assertEqual(unread("Run `workshop start <repo>` if 1 < 2, or see [it](/u).\n\n    workshop start <repo>\n"), [])

    def test_a_command_it_cannot_read_is_found_and_prose_is_not(self):
        self.assertEqual(commands("Open workshop now, in `~/x/workshop` or `workshop/42`."), [])
        self.assertEqual(commands("Run `workshop`, `workshop --json list` or ``workshop nope``."), ["", "--json", "nope"])
        self.assertEqual(commands("```bash\ncd x && workshop start a 1\nworkshop\n```\n\n~~~\nworkshop tick\n~~~\n"), ["start", "", "tick"])

    def test_an_indented_line_is_read_once_with_tabs_or_backticks(self):
        self.assertEqual(commands("Run this:\n\n\tworkshop nope\n"), ["nope"])
        self.assertEqual(commands("- Look:\n    - Run `workshop list`.\n"), ["list"])

    def test_a_block_ends_where_markdown_ends_it(self):
        self.assertEqual(commands("- Run:\n\n  ```\n  workshop nope\n\nOpen workshop now.\n"), ["nope"])
        self.assertEqual(commands("Look at `this.\n\nOpen workshop now` or later.\n"), [])
        self.assertEqual(commands("Wait for step\n10. Then run:\n\n    workshop nope\n"), ["nope"])

    def test_tutorials_come_first_in_the_docs(self):
        index = (DOCS / "index.md").read_text(encoding="utf-8")
        self.assertEqual(re.findall(r"^# (.+)$", index, re.MULTILINE)[0], "Tutorials")
        description = re.search(r"^description: (.+)$", index, re.MULTILINE)[1]
        self.assertIn("workshop", description)
        self.assertNotIn("workbench", description)


if __name__ == "__main__":
    unittest.main()
