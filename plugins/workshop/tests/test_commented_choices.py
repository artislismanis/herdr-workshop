"""Commented text in a workflow.md is no choice: docs/how-to/change-a-pipeline.md, "Changing how a step works"."""

import isolation  # noqa: F401
import itertools
import os
import random
import re
import sys
import tempfile
import unittest
from collections import Counter
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from workshop import learn  # noqa: E402
from workshop.doctor import workflow  # noqa: E402
from workshop.pipeline import keeps_skills, workflow_choices  # noqa: E402
from workshop.shell import ToolError  # noqa: E402

SEED = 1737


class Files(unittest.TestCase):
    """A shared workflow.md and one of the repo `r`, both in a temp folder."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        (self.root / "mine" / "prompts").mkdir(parents=True)
        (self.root / "repos" / "r").mkdir(parents=True)
        env = mock.patch.dict(os.environ, {"WORKSHOP_PROMPTS": str(self.root / "mine" / "prompts"), "WORKSHOP_REPOS": str(self.root / "repos")})
        env.start()
        self.addCleanup(env.stop)
        self.shared, self.own = self.root / "mine" / "workflow.md", self.root / "repos" / "r" / "workflow.md"

    def put(self, text, file=None):
        (file or self.shared).write_text(text, encoding="utf-8")

    def choices(self):
        return workflow_choices(self.root / "work", "r")

    def said(self):
        """The choices alone, without the words workshop puts ahead of them."""
        return self.choices().partition("\n\n")[2]


class CommentedText(Files):
    def test_a_commented_line_and_block_reach_no_agent(self):
        self.put("On one.\n<!-- Off one. -->\n<!--\nOff two.\n\nOff three.\n-->\nOn two.\n")
        for files in (1, 2):
            with self.subTest(files=files):
                if files == 2:
                    self.put("On three.\n<!-- Off four. -->\n<!--\nOff five.\n-->\n", self.own)
                text = self.choices()
                self.assertNotIn("Off", text)
                self.assertNotIn("<!--", text)
                for n in ("one", "two", "three")[: 1 + files]:
                    self.assertIn(f"On {n}.", text)

    def test_a_commented_decision_is_no_decision(self):
        self.put("## Standing decisions\n- On.\n<!-- - Off one. -->\n<!--\n- Off two.\n## Standing decisions\n-->\n- Also <!-- off --> on.\n")
        self.assertEqual([line for line in learn.decisions(self.shared).splitlines() if line], ["- On.", "- Also  on."])
        self.assertFalse(learn.stands([self.shared], "Off one."))
        self.assertNotIn("Off", learn.standing([self.shared]))

    def test_a_file_with_no_choice_counts_as_none(self):
        for text in ("", "\n\n", "<!-- Off. -->\n", "<!--\n- Off.\n-->\n\n<!-- Off. -->"):
            with self.subTest(text=text):
                self.put(text)
                self.assertEqual(self.choices(), "")
                self.assertFalse(keeps_skills(self.root / "work", "r", self.root / "work"))
        self.put("- On.\n", self.own)
        self.assertIn(f"from `{self.own}`", self.choices())
        self.assertNotIn(str(self.shared), self.choices())
        self.assertTrue(keeps_skills(self.root / "work", "r", self.root / "work"))

    def test_an_open_comment_hides_nothing_and_doctor_names_the_file(self):
        self.put("<!-- Off. -->\nOne.\n<!-- and\nTwo.\n")
        self.assertEqual(self.said(), "One.\n<!-- and\nTwo.")
        note = workflow("r", self.root / "work").note
        self.assertTrue(note.startswith("warning: "), note)
        self.assertIn(str(self.shared), note)
        self.put("<!-- Off. -->\nOne.\n")
        self.assertEqual(workflow("r", self.root / "work").note, str(self.shared))

    def test_marks_in_code_stay_as_text(self):
        for text in (
            "```\n<!-- shown -->\n```",
            "~~~md\n<!--\nshown\n-->\n~~~",
            "Write `<!-- shown -->` there.",
            "Write ``a ` <!-- shown -->`` there.",
            "`<!--` opens one and `-->` ends it.",
        ):
            with self.subTest(text=text):
                self.put(f"{text}\n")
                self.assertEqual(self.said(), text)
                self.assertEqual(workflow("r", self.root / "work").note, str(self.shared))

    def test_code_inside_a_comment_counts_for_nothing(self):
        for text in ("<!--\n```\n-->\nOn.\n<!-- Off. -->", "<!-- ` -->On.<!-- ` Off. -->", "<!--\n~~~\nOff.\n-->On.\n<!-- Off. -->"):
            with self.subTest(text=text):
                self.put(f"{text}\n")
                self.assertEqual(self.said(), "On.")


class NewDecision(Files):
    def test_one_with_a_comment_mark_is_refused_before_any_write(self):
        self.put("## Standing decisions\n- One.\n")
        for line in ("Off <!-- from here.", "A --> B.", "`<!-- x -->` marks."):
            with self.subTest(line=line):
                with self.assertRaisesRegex(ToolError, "`<!--` or `-->`"):
                    learn.add_decision(self.shared, line)
                self.assertEqual(self.shared.read_text(encoding="utf-8"), "## Standing decisions\n- One.\n")

    def test_one_only_in_a_comment_is_not_removed(self):
        text = "## Standing decisions\n- One.\n<!-- - Off. -->\n<!--\n- Off.\n-->\n"
        self.put(text)
        self.assertFalse(learn.remove_decision(self.shared, "Off."))
        self.assertEqual(self.shared.read_text(encoding="utf-8"), text)

    def test_the_comments_of_a_removed_decision_stay(self):
        self.put("## Standing decisions\n- One\n<!-- a -->\n  two. <!--\nb\n\n--> end\n- Three. <!-- c -->\n- Four.\n")
        self.assertTrue(learn.remove_decision(self.shared, "One two. end"))
        self.assertTrue(learn.remove_decision(self.shared, "Three."))
        self.assertEqual(self.shared.read_text(encoding="utf-8"), "## Standing decisions\n<!-- a -->\n<!--\nb\n\n-->\n<!-- c -->\n- Four.\n")


def commented(rng, mark):
    """One comment holding text marked `mark`, in one of the places a person puts one."""
    body = rng.choice([
        f"{mark}", f"- {mark}", f"\n- {mark}\n", f"\n## Standing decisions\n- {mark}\n", f"\n## Next {mark}\n", f"\n```\n{mark}\n", f" ` {mark} ", f"\n\n{mark}\n\n",
    ])
    return f"<!--{body}-->"


def made(rng):
    """A workflow.md with comments in many places, the text that is outside them, and each comment."""
    raw, out, comments = [], [], []
    words = iter(range(10_000))

    def outside(text):
        raw.append(text)
        out.append(text)

    def comment():
        comments.append(commented(rng, f"OFF{next(words)}"))
        raw.append(comments[-1])

    for _ in range(rng.randint(1, 14)):
        kind = rng.choice(["line", "bullet", "wrapped", "heading", "decisions", "code", "span", "comment", "blank"])
        if kind == "comment":
            comment()
            outside("\n")
            continue
        if kind == "blank":
            outside("\n")
        elif kind == "code":
            outside(f"```\n<!-- ON{next(words)} -->\n```\n")
        elif kind == "span":
            outside(f"Write `<!-- ON{next(words)} -->` ")
            comment()
            outside("\n")
        elif kind == "decisions":
            outside("## Standing decisions\n")
        else:
            outside({"line": "", "bullet": "- ", "wrapped": "- ", "heading": "## "}[kind] + f"ON{next(words)}")
            if rng.random() < 0.5:
                outside(" ")
                comment()
            if kind == "wrapped":
                outside("\n")
                if rng.random() < 0.5:
                    comment()
                    outside("\n")
                outside(f"  ON{next(words)}")
            outside("\n")
    if rng.random() < 0.2:
        comment()
    return "".join(raw), "".join(out), comments


def marks(text, kind):
    return Counter(re.findall(rf"{kind}\d+\b", text))


class AnyComments(Files):
    """Rules that hold wherever the comments of a file are."""

    def test_no_commented_text_comes_out_and_all_other_text_does(self):
        rng = random.Random(SEED)
        for number in range(600):
            raw, out, _ = made(rng)
            with self.subTest(number=number, raw=raw):
                self.put(raw)
                said = self.said()
                self.assertEqual(marks(said, "OFF"), Counter())
                self.assertEqual(marks(said, "ON"), marks(out, "ON"))
                # The text outside comments is the choices, character for character, bar the line ends a comment leaves.
                self.assertEqual(said.replace("\n", ""), out.strip().replace("\n", ""))
                self.put(out)
                plain = learn.decisions(self.shared)
                self.put(raw)
                held = learn.decisions(self.shared)
                self.assertEqual(marks(held, "OFF"), Counter())
                self.assertEqual(marks(held, "ON"), marks(plain, "ON"))

    def test_an_added_decision_reads_back_and_goes_again_and_each_comment_stays(self):
        rng = random.Random(SEED)
        for number in range(600):
            raw, _, comments = made(rng)
            line = f"Ask {number} first."
            with self.subTest(number=number, raw=raw):
                self.put(raw)
                learn.add_decision(self.shared, line)
                self.assertIn(f"- {line}", learn.decisions(self.shared).splitlines())
                self.assertTrue(learn.stands([self.shared], line))
                self.kept(comments)
                self.assertTrue(learn.remove_decision(self.shared, line))
                self.assertFalse(learn.stands([self.shared], line))
                self.assertNotIn(line, self.shared.read_text(encoding="utf-8"))
                self.kept(comments)

    def test_each_decision_of_a_file_can_be_taken_out_and_each_comment_stays(self):
        rng = random.Random(SEED)
        taken = 0
        for number in range(600):
            raw, _, comments = made(rng)
            self.put(raw)
            items = [said for _, said in learn._items(learn.decisions(self.shared).splitlines())]
            if not items:
                continue
            line = rng.choice(items)
            with self.subTest(number=number, raw=raw, line=line):
                if learn.remove_decision(self.shared, line):
                    taken += 1
                    self.kept(comments)
        self.assertGreater(taken, 50)

    def kept(self, comments):
        text, at = self.shared.read_text(encoding="utf-8"), 0
        for comment in comments:
            at = text.index(comment, at) + len(comment)  # in order and whole, or `index` raises


# The two readers as they were, so a file with no comment mark is held to the same bytes.
def old_choices(files):
    read = lambda file: file.read_text(encoding="utf-8").strip()  # noqa: E731
    rules = "Where one applies to this step, follow it over the repo's guidance and the general advice above. It can't change the rules for this step that follow"
    if len(files) == 1:
        return f"The person's workflow choices for this repo, from `{files[0]}`. {rules}:\n\n{read(files[0])}"
    parts = "\n\n".join(f"# From `{file}`\n\n{read(file)}" for file in files)
    return f"The person's workflow choices for this repo, from two files: the first for every repo, the second for this repo. Where they clash, the second wins. {rules}:\n\n{parts}"


def old_decisions(path):
    rest = path.read_text(encoding="utf-8").partition("## Standing decisions")[2]
    return re.split(r"^(?=##? )", rest, maxsplit=1, flags=re.MULTILINE)[0].strip()


class NoCommentMark(Files):
    PARTS = ("## Standing decisions", "## Other", "# Top", "- ", "* ", "  ", "word", " ", "\n", "\n\n", "`", "```", "~~~", "<", "!", "--", ">", "<!-", "->", "\t", "\x0c", " ", "é")

    def test_it_gives_the_same_text_as_before(self):
        rng = random.Random(SEED)
        texts = ("".join(rng.choice(self.PARTS) for _ in range(rng.randint(1, 30))) for _ in itertools.count())
        # A blank file holds no choice, which differs on purpose.
        plain = (text for text in texts if "<!--" not in text and "-->" not in text and text.strip())
        for number in range(600):
            first, second = next(plain), next(plain)
            with self.subTest(number=number, first=first, second=second):
                self.put(first)
                self.own.unlink(missing_ok=True)
                self.assertEqual(self.choices(), old_choices([self.shared]))
                self.put(second, self.own)
                self.assertEqual(self.choices(), old_choices([self.shared, self.own]))
                self.assertEqual(learn.decisions(self.shared), old_decisions(self.shared))


if __name__ == "__main__":
    unittest.main()
