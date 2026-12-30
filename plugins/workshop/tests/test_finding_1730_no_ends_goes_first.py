"""A no ends each go it reaches, also where the search for a used go fails. That search is for the words of the reply alone. features/typed_go.md, Taking a go back."""

import isolation  # noqa: F401
import unittest
from unittest import mock

import test_decision_number_go as base
from workshop.features import typed_go


class NoEndsGoesFirst(base.Merges):
    def ends_all(self):
        """Each no here names the merge, which has no go, and reaches the unused go on the gate."""
        merge = self.of("merge")
        self.gate()
        gate = self.number("1")
        for text in (f"wait {merge} minutes", f"don't merge {merge}", f"no {merge} and {gate}"):
            with self.subTest(text):
                self.type("approve r/1")
                self.assertEqual(len(self.files()), 1)
                self.type(text)
                self.assertEqual(self.files(), [])
                self.type("stop")

    def test_with_every_repo_readable(self):
        self.ends_all()

    def test_with_a_repo_that_has_no_path_in_the_config(self):
        with (self.tmp / "config.toml").open("a", encoding="utf-8") as config:
            config.write("[repos.t]\nbase = 'main'\n")
        self.ends_all()

    def test_with_a_checkout_whose_remote_cannot_be_read(self):
        with mock.patch.object(typed_go, "github_repo", side_effect=FileNotFoundError("git")):
            self.ends_all()


for name in dir(base.Merges):  # its own tests run in their own file
    if name.startswith("test_") and name not in vars(NoEndsGoesFirst):
        setattr(NoEndsGoesFirst, name, None)


if __name__ == "__main__":
    unittest.main()
