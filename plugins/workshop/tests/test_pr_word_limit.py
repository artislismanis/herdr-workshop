"""`pr-text` hears that its description is too long before it ends: docs/reference/pipelines.md, "The PR description"."""

import isolation  # noqa: F401
import random
import re
import unittest

import test_early_pr as early
from fakes import old_order
from workshop.engine_base import pr_text
from workshop.pr_folds import LABELS, MOST_WORDS, _has_steps, _not_passed, faults, summary, words_on_top

TOLD = "Workshop counted your PR description"
COUNT = re.compile(r"first fold has (\d+) words, and the limit is (\d+)")


def described(words, failed=False, extra=""):
    """A `pr.md` with that many words above its first fold, before workshop adds any line."""
    rows = early.ROWS + ("| The old ones go | fail | `a.py:2` |\n" if failed else "")
    top = "**What:** Moves the facts.\n**Why:** Why{}\n**Context:** One page.\n**Check before you merge:** The move.\n"
    rest = f"\n## Testing\n\n{rows}\n## How to revert\n\nRevert the squash commit.\n{extra}"
    more = words - words_on_top(top.format(""))
    return f"DE-1 Move the facts\n\n{top.format(' word' * more)}{rest}"


def old_faults(text):
    """`faults` with the limit checked in its own body. The one in `pr_folds` must refuse the same texts."""
    found = summary(text)
    named = [label for label, _ in found]
    problems = [f"The description has no `**{label}:**` line in a summary on top." for label in LABELS if label not in named]
    problems += [f"The `**{label}:**` line on top is empty." for label, said in found if not said]
    if not problems and named != list(LABELS):
        problems.append(f"The summary must have these lines once each, in this order: {', '.join(f'`**{label}:**`' for label in LABELS)}.")
    left = [why for why, true in (("a criterion that is not a pass", _not_passed(text.splitlines())), ("a release step", _has_steps(text))) if true]
    if left and re.match(r"\W*(nothing|none)\b", dict(found).get(LABELS[-1], ""), re.IGNORECASE):
        problems.append(f"`{LABELS[-1]}` says there is nothing, but the description has {' and '.join(left)}.")
    if (count := words_on_top(text)) > MOST_WORDS:
        problems.append(f"The part above the first fold has {count} words, and the limit is {MOST_WORDS}. That counts the lines workshop adds for criteria that are not a pass. It also counts a section that can't fold, as it leaves a code block open or has a `<details>` line of its own.")
    return problems


class Words(early.Early):
    def to_pr_text(self, early_pr=False):
        self.begin(pipeline=self.pipeline() if early_pr else old_order(self.pipeline()))
        self.says("build")
        if early_pr:
            self.now += early.CI_SETTLE + 1
        else:
            self.says("qa", early.PASS) if self.at() == "qa" else None
        if self.at() == "proof":
            self.says("proof", early.PASS)
        self.says("ai-review", early.PASS)
        self.assertEqual(self.at(), "pr-text", self.run_.reason)

    def writes(self, text):
        """Ends a turn of `pr-text` with this `pr.md`, or with none."""
        path = self.kept() / "pr.md"
        path.unlink(missing_ok=True)
        if text is not None:
            path.write_text(text, encoding="utf-8")
        self.run_ = self.finish_agent(self.run_, self.run_.step_agent, "pr-text", early.READY)

    def messages(self):
        return [text for _, text in self.tools.prompts if text.startswith(TOLD)]

    def refusals(self):
        """The reports of `open-pr` that sent the text back."""
        return [text for path in self.kept().glob("open-pr*.md") if "VERDICT: FAILED" in (text := path.read_text(encoding="utf-8"))]


class PrTextCount(Words):
    def test_exactly_the_limit_ends_the_step(self):
        self.to_pr_text()
        self.writes(described(MOST_WORDS))
        self.assertEqual((self.messages(), self.refusals()), ([], []))
        self.assertNotEqual(self.at(), "pr-text", self.run_.reason)
        self.assertEqual(self.tools.created, 1)

    def test_one_word_over_gets_a_new_turn_in_the_same_agent(self):
        self.to_pr_text()
        agent, rounds = self.run_.step_agent, len(self.prompts("pr-text"))
        self.writes(described(MOST_WORDS + 1))
        self.assertEqual((self.at(), self.run_.step_agent, len(self.prompts("pr-text")), self.refusals()), ("pr-text", agent, rounds, []))
        (told,) = self.messages()
        self.assertEqual(COUNT.search(told).groups(), (str(MOST_WORDS + 1), str(MOST_WORDS)))
        self.assertEqual(self.tools.prompts[-1][0], agent)

    def test_the_lines_workshop_adds_count_too(self):
        self.to_pr_text()
        self.writes(described(MOST_WORDS, failed=True))
        self.assertEqual(self.at(), "pr-text", self.run_.reason)
        self.assertGreater(int(COUNT.search(self.messages()[0])[1]), MOST_WORDS)

    def test_the_shortened_text_opens_the_pr(self):
        self.to_pr_text()
        self.writes(described(MOST_WORDS + 1))
        self.writes(described(MOST_WORDS - 5))
        self.assertEqual((self.tools.created, self.refusals()), (1, []))
        self.assertEqual(words_on_top(self.tools.created_with[1]), MOST_WORDS - 5)

    def test_a_text_still_too_long_goes_to_open_pr_and_the_next_round_is_checked_again(self):
        self.to_pr_text()
        self.writes(described(MOST_WORDS + 1))
        self.writes(described(MOST_WORDS + 1))
        (refused,) = self.refusals()
        self.assertEqual(COUNT.search(refused).groups(), COUNT.search(self.messages()[0]).groups())
        self.assertEqual((len(self.messages()), self.at(), self.tools.created), (1, "pr-text", 0), self.run_.reason)
        self.writes(described(MOST_WORDS + 2))
        self.assertEqual((len(self.messages()), self.at()), (2, "pr-text"), self.run_.reason)

    def test_a_missing_or_empty_file_is_left_to_open_pr(self):
        for text in (None, ""):
            with self.subTest(text=text):
                self.setUp()
                self.to_pr_text()
                self.writes(text)
                self.assertEqual(self.messages(), [])
                self.assertIn("is missing or empty", self.refusals()[0])

    def test_a_pr_that_opened_early_is_checked_at_pr_text_too(self):
        self.to_pr_text(early_pr=True)
        self.writes(described(MOST_WORDS + 1))
        self.assertEqual((self.at(), len(self.messages())), ("pr-text", 1), self.run_.reason)
        self.writes(described(MOST_WORDS))
        self.assertNotEqual(self.at(), "pr-text", self.run_.reason)
        self.assertEqual(words_on_top(self.tools.edited_with[1]), MOST_WORDS)


class Generated(Words):
    def made(self, random_):
        """A `pr.md` of any length, with the parts that change what counts."""
        extra = random_.choice(["", "\n## Release steps\n\n- Run the load again.\n", "\n## After merge\n\n- [ ] After merge: read the log.\n", "\n## Notes\n\n```\nleft open\n"])
        text = described(random_.randint(20, 140), failed=random_.random() < 0.5, extra=extra)
        return random_.choice(["", "\n\n"]) + random_.choice([text, "# " + text, text.replace("\n", "\r\n")])

    def test_the_message_and_the_refusal_give_the_same_count(self):
        random_, path = random.Random(1512), self.kept() / "pr.md"
        step = {"id": "pr-text"}
        self.begin()
        for _ in range(300):
            path.write_text(self.made(random_), encoding="utf-8", newline="")
            told, refused = self.engine._long_told(self.run_, step), pr_text(path, "DE-1", [])[2]
            self.assertEqual(COUNT.findall(told), COUNT.findall(refused), path.read_text(encoding="utf-8"))

    def test_the_same_texts_are_refused_as_with_the_limit_checked_in_faults(self):
        random_, counts = random.Random(1512), set()
        for _ in range(1000):
            body = "\n".join(self.made(random_).strip().splitlines()[1:]).strip()
            counts.add(words_on_top(body))
            self.assertEqual(faults(body), old_faults(body), body)
        self.assertLessEqual({MOST_WORDS - 1, MOST_WORDS, MOST_WORDS + 1}, counts)

    def test_each_round_is_told_at_most_once(self):
        random_ = random.Random(1512)
        for _ in range(8):
            with self.subTest():
                self.setUp()
                self.to_pr_text()
                told = {}
                for _ in range(8):
                    if self.at() != "pr-text" or self.run_.stands != "working":
                        break
                    round_, before = len(self.prompts("pr-text")), len(self.messages())
                    self.writes(self.made(random_))
                    told[round_] = told.get(round_, 0) + len(self.messages()) - before
                self.assertLessEqual(max(told.values()), 1, told)


if __name__ == "__main__":
    unittest.main()
