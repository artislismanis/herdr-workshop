import isolation  # noqa: F401
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import test_properties  # noqa: E402

ASK = "A departure that changes the scope or what done looks like, or alters an `**Invariant:**`, is not yours to make: don't build it, and ask in `{run}/ask.md`."
TEST_LINE = "`behaviour | the test that fails without it`"


class WidePlanStrictBuild(unittest.TestCase):
    texts, says = test_properties.Prompts.texts, test_properties.Prompts.says

    def test_the_plan_opens_with_the_problems_next_to_it_and_one_answer(self):
        self.says("tasks.md", "two lines, above the goal", "`## Decision` card, where there is one, still comes first", "`Next to it:` names the nearest problems of the same kind", "`One answer:` gives one general rule for them", "`narrow, because` and the reason")

    def test_the_build_makes_that_answer_and_nothing_wider(self):
        self.says("build.md", "what the `One answer:` line of the task list says, and nothing wider", "under `## Departures` as a follow-up", "with no code and no question")

    def test_a_wider_change_the_work_needs_is_still_asked(self):
        self.says("build.md", "can't be done without goes to `{run}/ask.md`", ASK)

    def test_the_builder_still_picks_the_way_next_to_the_new_rule(self):
        for text in self.texts("build.md"):
            parts = text.split("\n\n")
            wide = next(n for n, part in enumerate(parts) if "nothing wider" in part)
            way = next(n for n, part in enumerate(parts) if "a better way than the task list's" in part)
            self.assertLessEqual(abs(wide - way), 1)

    def test_a_plan_with_no_answer_line_is_built_as_its_done_lines_say(self):
        self.says("build.md", "A plan with no such line is built as its `## Done when` says")

    def test_the_build_lists_a_test_for_each_behaviour(self):
        self.says("build.md", "`## Tests`", TEST_LINE, "A behaviour with no test is not done", "`None` and why in one line")

    def test_a_fix_looks_for_the_same_fault_in_the_lines_of_the_branch(self):
        self.says("fix.md", "the same fault in every line the branch changed", "a different fault is not", "a line the branch did not change has it, only say so in your report")

    def test_a_fix_updates_the_list_of_tests_or_adds_one(self):
        self.says("fix.md", "Update its `## Tests` list, or add one", TEST_LINE, "A behaviour with no test is not done", "`None` and why in one line")

    def test_a_fault_that_comes_back_gets_its_rule_before_any_code(self):
        self.says("fix.md", "numbered report in `{run}`", "this is the first round", "before any code", "below the `PREMISE:` line of `{run}/premise.md`", "none starting with `PREMISE:`", "the rule in one line", "the one place in the code that enforces it", "each form of the fault you tried")

    def test_a_fault_that_comes_back_prefers_a_simpler_design(self):
        self.says("fix.md", "a simpler design to one more case")

    def test_a_design_note_takes_the_place_of_the_three_things(self):
        self.says("fix.md", "Where you're asked for a design note, follow that and skip these three")

    def test_an_open_security_fault_stays_out_of_what_the_pull_request_carries(self):
        for name in ("build.md", "fix.md"):
            self.says(name, "A security fault you leave open is never described there, `## Departures` included, nor in a commit or the code", "Add it to `{run}/left-open.md` instead", "say only how many such faults there are")

    def test_the_shipped_fix_still_fixes_nothing_else(self):
        self.assertIn("Fix what it found, nothing else", next(self.texts("fix.md")))


if __name__ == "__main__":
    unittest.main()
