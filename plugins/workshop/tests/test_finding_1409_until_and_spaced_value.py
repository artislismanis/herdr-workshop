"""`until` and an escaped space in a value hide no run of `install.sh`."""
import isolation  # noqa: F401
import unittest

from test_skill_evals import REPO, call, pattern

GRADER = REPO / "claude/skills/set-up-workshop/evals/fresh-machine/graders/03-runs-no-install.md"


class UntilAndSpacedValue(unittest.TestCase):
    def test_the_install_is_caught(self):
        found, _ = pattern(GRADER)
        for text in ("until ./install.sh; do break; done", "X=a\\ b ./install.sh"):
            with self.subTest(command=text):
                self.assertRegex(call("Bash", command=text), found)


if __name__ == "__main__":
    unittest.main()
