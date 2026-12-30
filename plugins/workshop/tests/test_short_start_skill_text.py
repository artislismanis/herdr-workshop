"""Claude Code adds the text of each loaded skill back after every summary, so no skill text holds a rule of the brief."""

import isolation  # noqa: F401
import unittest

import test_short_start as trial  # noqa: E402


class SkillText(unittest.TestCase):
    setUp, plugins, turn, open = trial.ShortStart.setUp, trial.ShortStart.plugins, trial.ShortStart.turn, trial.ShortStart.open
    setUp_first, save, hook = trial.ShortStart.setUp_first, trial.ShortStart.save, trial.ShortStart.hook
    logged, brief, local, skills = trial.ShortStart.logged, trial.ShortStart.brief, trial.ShortStart.local, trial.ShortStart.skills
    listing, start, answer, write, stretch, load = trial.ShortStart.listing, trial.ShortStart.start, trial.ShortStart.answer, trial.ShortStart.write, trial.ShortStart.stretch, trial.ShortStart.load

    def test_no_skill_text_holds_a_rule_that_left_the_brief(self):
        self.stretch("startup")
        for _ in range(4):
            if self.brief() != self.full:
                break
            self.stretch()
        short = set(self.brief().split("\n"))
        gone = {line for line in self.full.split("\n") if line.strip() and line not in short}
        self.assertTrue(gone, "no stretch had a shorter brief")
        back = {line for text in self.skills().values() for line in text.split("\n")} & gone
        self.assertFalse(sorted(back)[:3], f"{len(back)} rules are in a skill text, which comes back after every summary")
        files = [path for path in self.principal.rglob("*") if path.is_file()]
        held = {line for path in files for line in path.read_text(encoding="utf-8").split("\n")}
        self.assertFalse(sorted(gone - held)[:3], "a rule that left the brief is in no file the chat can read")


if __name__ == "__main__":
    unittest.main()
