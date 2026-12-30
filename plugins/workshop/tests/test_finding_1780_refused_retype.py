"""A go that a no ended stays ended where the hook saves nothing for the same words typed again. features/typed_go.md, Taking a go back."""

import isolation  # noqa: F401
import unittest

import test_typed_go as base
from workshop.shell import ToolError


class RefusedRetype(base.Typed):
    def ended_then_typed_again(self, text, no, command, spoil, why):
        self.type(text)
        self.type(no)
        self.assertNotEqual(self.run_main(*command)[0], 0)
        spoil()
        said = self.type(text)
        self.assertIn("Nothing was saved", said)
        self.assertIn(why, said)
        self.assertNotEqual(self.run_main(*command)[0], 0, "the go that the no ended counts again")

    def test_a_number_that_fits_two_repos_by_then(self):
        self.gate()

        def spoil():
            self.repos("r", "s")
            self.numbers["o/s", "1"] = base.OPEN

        self.ended_then_typed_again("approve #1", "no #1", ("approve", "r/1"), spoil, "fits r and s")

    def test_github_gives_no_answer_by_then(self):
        self.ended_then_typed_again("queue #7", "no #7", ("queue", "r/7"), lambda: self.numbers.update({("o/r", "7"): ToolError("no answer")}), "can't be read")

    def test_a_retype_that_the_hook_saved_counts(self):
        for text in ("queue #7", "no #7", "queue #7"):
            self.type(text)
        self.assertEqual(self.queue(), "Queued r/7.")


if __name__ == "__main__":
    unittest.main()
