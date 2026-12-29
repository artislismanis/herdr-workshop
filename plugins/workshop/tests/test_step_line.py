"""What the landing engine and the gate brief count as a release step: docs/how-to/deploy.md."""

import isolation  # noqa: F401
import random
import sys
import tempfile
import time
import unittest
from itertools import product
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from workshop.engine_base import NO_STEPS, is_step  # noqa: E402
from workshop.engine_after_merge import _steps_by_heading  # noqa: E402
from workshop.gate_background import release_steps  # noqa: E402

NOTHING = ("---", "***", "___", "- - -", "-", "*", "+", "<!-- none -->", "- <!-- none -->", "1.", "2)", "- ---", "- --", "* - --", "1. - --", "None. <!-- why -->", "<!-- a --> <!-- b -->", "<!-->", "<!--->", "    None.")
STEPS = ("- Restart it. <!-- once -->", "<!-- a --> Restart it. <!-- b -->", "Restart it.", "1. Restart it.", "...", "--")
STEPS += ("- 2024.", "- 5.", "90.", "    <!-- analytics -->", "\t<!-- analytics -->", "    ---", "<!-- left open", "<!---> Restart it. <!-- x -->")


def landing(under):
    return _steps_by_heading([under.splitlines()])


def brief(under, name):
    with tempfile.TemporaryDirectory() as folder:
        Path(folder, name).write_text(f"## Release steps\n\n{under}\n")
        lines = release_steps(SimpleNamespace(pr=""), Path(folder))
    return [line for line in lines if line.startswith("Release step ")]


class StepLine(unittest.TestCase):
    def test_the_landing_engine_counts_no_line_that_shows_nothing(self):
        for line in NOTHING:
            with self.subTest(line):
                self.assertEqual(landing(line), [])

    def test_the_gate_brief_lists_no_line_that_shows_nothing(self):
        for name in ("build.md", "release.md"):
            for line in NOTHING:
                with self.subTest(name=name, line=line):
                    self.assertEqual(brief(line, name), [])

    def test_both_callers_list_a_step(self):
        for line in STEPS:
            with self.subTest(line):
                self.assertEqual(landing(line), [line])
                for name in ("build.md", "release.md"):
                    self.assertEqual(len(brief(line, name)), 1, name)

    def test_a_line_with_visible_text_stays_a_step_as_written(self):
        pick = random.Random(1421)
        words = ("Restart", "it", "none", "no", "n/a", "nothing", "x", "-", "*", "...", "3.", "2024.", "|")
        for _ in range(3000):
            text = " ".join(pick.choice(words) for _ in range(pick.randint(1, 4)))
            if not any(word in text for word in ("Restart", "it", "x", "2024.", "|")):
                text += " Restart"
            comments = [f"<!-- {pick.choice(words)} -->" for _ in range(2)]
            before, after = pick.choice(("", comments[0] + " ")), pick.choice(("", " " + comments[1]))
            line = pick.choice(("", "- ", "* ", "+ ", "1. ")) + before + text + after
            self.assertTrue(is_step(line), line)
            self.assertEqual(landing(line), [line])
        self.assertFalse({word for word in NO_STEPS if is_step(f"<!-- a --> {word}. <!-- b -->")})

    def test_every_short_mix_of_marks_is_read_as_markdown_reads_it(self):
        def blank(line):
            marks = "".join(line.split())
            if not marks or len(marks) > 2 and marks in (len(marks) * mark for mark in "-*_"):
                return True
            return line[0] in "-*+" and line[1:2] in ("", " ") and blank(line[1:].strip())

        for size in range(1, 8):
            for marks in product("-*_+ ", repeat=size):
                line = "".join(marks).strip()
                self.assertEqual(is_step(line), not blank(line), line)
                self.assertEqual(is_step(f"1. {line}"), not blank(line), f"1. {line}")

    def test_a_long_line_of_marks_is_judged_in_under_a_second(self):
        for line in ("- " * 32_000, "- " * 32_000 + "x", "x" + "- " * 32_000, "* " * 32_000 + "- --", "-" + " " * 64_000 + "x", "x" + " " * 64_000 + "-"):
            start = time.process_time()
            is_step(line)
            self.assertLess(time.process_time() - start, 1, line[:8])

    def test_the_gate_brief_lists_a_step_among_generated_comments(self):
        pick = random.Random(1421)
        for _ in range(100):
            around = [pick.choice(("", "<!-- once --> ", "<!-- none --> ")) for _ in range(2)]
            line = pick.choice(("", "- ", "1. ")) + around[0] + f"Restart {pick.randint(0, 99)}. " + around[1]
            self.assertEqual(len(brief(line, "build.md")), 1, line)

    def test_both_callers_keep_a_comment_over_several_lines(self):
        under = "<!--\nAn old note\n-->"
        self.assertEqual(landing(under), under.splitlines())
        self.assertEqual(len(brief(under, "build.md")), 1)

    def test_a_section_with_a_code_block_is_kept_whole(self):
        under = "Add this:\n```\n<!-- marker -->\n---\n```"
        self.assertEqual(landing(under), under.splitlines())

    def test_the_gate_brief_lists_a_comment_in_a_code_block(self):
        self.assertEqual(len(brief("```\n<!-- marker -->\n```", "build.md")), 1)


if __name__ == "__main__":
    unittest.main()
