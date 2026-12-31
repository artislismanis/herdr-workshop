"""The example workflow.md that ships, and what tells a session or the Principal about choices and rules."""

import isolation  # noqa: F401
import os
import re
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from workshop.pipeline import workflow_choices  # noqa: E402
from workshop.tools import principal_brief  # noqa: E402

PLUGIN = Path(__file__).resolve().parents[1]
REPO = PLUGIN.parents[1]
EXAMPLE = (PLUGIN / "examples" / "workflow.md").read_text(encoding="utf-8")
CHOICES = (
    "Build a site and dry-run its deploy before you call it ready.",
    "Load a named prose skill before you write a file, a commit message or a PR.",
    "Check the built code instead of running a second check of a plan.",
    "Test and fix dependency updates without asking. Bring one only after a fix has failed.",
)
SWITCHED_OFF = re.compile(r"^<!-- - (.+) -->$", re.MULTILINE)


class Example(unittest.TestCase):
    def test_as_copied_it_gives_no_choice_and_each_line_gives_its_own_alone(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            file = root / "mine" / "workflow.md"
            (root / "mine" / "prompts").mkdir(parents=True)
            with mock.patch.dict(os.environ, {"WORKSHOP_PROMPTS": str(root / "mine" / "prompts"), "WORKSHOP_REPOS": str(root / "repos")}):
                file.write_text(EXAMPLE, encoding="utf-8")
                self.assertEqual(workflow_choices(root / "work", "r"), "")
                self.assertEqual(tuple(SWITCHED_OFF.findall(EXAMPLE)), CHOICES)
                for choice in CHOICES:
                    with self.subTest(choice=choice):
                        file.write_text(EXAMPLE.replace(f"<!-- - {choice} -->", f"- {choice}"), encoding="utf-8")
                        self.assertEqual(workflow_choices(root / "work", "r").partition("\n\n")[2], f"- {choice}")

    def test_each_setting_it_names_is_in_the_example_config(self):
        config = (PLUGIN / "config.example.toml").read_text(encoding="utf-8")
        for name in ("without_me", "second_check", "budget_stop", "prose_skill"):
            with self.subTest(name=name):
                self.assertIn(f"`{name}`", EXAMPLE)
                self.assertRegex(config, rf"(?m)^(# )?{name} = ")

    def test_the_guide_links_it(self):
        guide = (REPO / "docs" / "how-to" / "change-a-pipeline.md").read_text(encoding="utf-8")
        self.assertIn("(../../plugins/workshop/examples/workflow.md)", guide)


class Rules(unittest.TestCase):
    def test_your_own_sessions_are_told_to_skip_commented_text(self):
        rules = (REPO / "claude" / "rules" / "workbench.md").read_text(encoding="utf-8")
        self.assertIn("Text in an HTML comment there is no choice of mine, so skip it.", rules)

    def test_the_principal_has_the_rules_on_pace(self):
        brief = principal_brief()
        for rule in (
            "Have the first check read the whole change and list every fault at once, security faults too.",
            "Put new scope in its own work item. Never add it to a running one in a comment.",
            "File new ideas behind the current plan. One goes ahead only where it speeds delivery, or stops work from being lost.",
        ):
            with self.subTest(rule=rule):
                self.assertIn(f"\n- {rule}\n", brief)

    def test_the_principal_has_one_line_on_how_to_word_a_decision(self):
        brief = principal_brief()
        self.assertEqual(brief.count("One issue, three checked options, one recommendation."), 1)
        for gone in ("Give brief context that stands on its own", "Name one issue", "Give three options, each with its trade-off", "End with one recommendation", "Name a run by its work item and title"):
            with self.subTest(gone=gone):
                self.assertNotIn(gone, brief)


if __name__ == "__main__":
    unittest.main()
