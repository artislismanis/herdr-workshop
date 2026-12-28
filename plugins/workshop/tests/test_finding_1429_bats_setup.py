"""A `bats` test that fails in `setup` keeps the name of its file, so the same title in another file holds nothing: features/red_base.md."""
import isolation  # noqa: F401
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import test_red_base as red  # noqa: E402


def lines(file):
    """As bats 1.13.0 writes a test whose `setup` fails."""
    return ["##[group]Run bats tests/", "1..1", "not ok 1 adds", f"# (from function `setup' in test file {file}, line 2)", "#   `false' failed", "##[error]Process completed with exit code 1."]


class ASetupFailure(red.Held):
    def test_the_same_title_in_another_file_goes_back(self):
        run = self.at_ci()
        self.base_red(lines=lines("tests/a.bats"))
        self.pr_red(lines=lines("tests/b.bats"))
        self.assert_went_back(self.later(run))


if __name__ == "__main__":
    unittest.main()
