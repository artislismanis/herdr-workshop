"""A go never ends itself by a word such as `not` in its own change. features/typed_go.md, Taking a go back."""

import isolation  # noqa: F401
import unittest

import test_decision_number_go as base
import test_typed_go

CHANGES = ("do not split it", "don't add a table", "rename it, not now", "wait for the API first")


class OwnWords(base.Decisions):
    def sent(self, *texts):
        """The exit code and the error of the command that the hook gives for the last of these."""
        self.plan_asks()
        for text in texts:
            said = self.type(text.format(n=self.number("1")))
        self.assertIn("is saved", said)
        code, _, err = self.run_main(*self.line(said))
        return code, err

    def test_a_change_typed_after_the_item_counts(self):
        for item in ("#1", "r/1", "{n}"):
            for change in CHANGES:
                with self.subTest(item=item, change=change):
                    code, err = self.sent(f"{item} send back: {change}")
                    self.assertEqual(code, 0, err)

    def test_the_same_change_typed_twice_counts(self):
        code, err = self.sent(*["#1 send back: do not split it"] * 2)
        self.assertEqual(code, 0, err)

    def test_the_same_change_again_after_a_no_counts(self):
        code, err = self.sent("#1 send back: do not split it", "no #1", "#1 send back: do not split it")
        self.assertEqual(code, 0, err)

    def test_a_later_no_still_ends_it(self):
        self.plan_asks()
        said = self.type("#1 send back: do not split it")
        self.type("no #1")
        self.write(test_typed_go.user("#1 send back: do not split it"))
        self.assertIn("the person said no after it", self.run_main(*self.line(said))[2])


if __name__ == "__main__":
    unittest.main()
