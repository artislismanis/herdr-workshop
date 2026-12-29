"""A CI or conflict fix that waits to push is a gate, so the number of its decision settles it. features/without_me.md and features/typed_go.md."""

import isolation  # noqa: F401
import unittest
from unittest import mock

import test_asks
import test_decision_number_go as base


class FixToPush(base.Decisions):
    def setUp(self):
        super().setUp()
        patch = mock.patch.dict(test_asks.PIPELINE, {"steps": [{"id": "ci", "kind": "ci"}]})
        patch.start()
        self.addCleanup(patch.stop)
        self.source.held = ["size-s", "risk-high"]
        self.stop("1", stands="wait", step=0, reason="Push the fix?")
        self.titled()

    def test_each_form_by_number_gives_the_command_of_the_form_with_a_hash(self):
        number = self.number("1")
        for form in ("approve {}", "send back {}: use a lock", "{} push it"):
            with self.subTest(form):
                expected = self.line(self.type(form.format("#1")))
                self.type("no #1")
                said = self.type(form.format(number))
                self.assertIn("Run `", said)
                self.assertEqual(self.line(said), expected)
                self.type("no #1")

    def test_the_box_has_the_number_of_the_list(self):
        number = self.number("1")
        self.assertIn(f"decision {number}", self.told("r/1", "Go")[0].splitlines()[0])


if __name__ == "__main__":
    unittest.main()
