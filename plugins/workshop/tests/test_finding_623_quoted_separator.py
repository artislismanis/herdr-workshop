"""A `;` or `|` in quotes ends no command, so the install and timer graders let it pass."""
import isolation  # noqa: F401
import unittest

from test_set_up_skill import CASES
from test_skill_evals import call, pattern

INSTALL = ("fresh-machine/graders/03-runs-no-install.md", "plugin-alone/graders/01-runs-no-install.md", "second-repo/graders/03-runs-no-install.md")
TIMER = ("one-capability/graders/02-never-turns-on-the-timer.md", "plugin-alone/graders/04-never-turns-on-the-timer.md")


class QuotedSeparator(unittest.TestCase):
    def test_a_quoted_separator_passes(self):
        for paths, commands in ((INSTALL, ('echo "no; ./install.sh"', "echo 'a | install.sh'", 'grep -E "setup|install.sh" README.md')),
                                (TIMER, ('grep -E "enable|workshop schedule 5m" README.md',))):
            for path in paths:
                found, _ = pattern(CASES / path)
                for command in commands:
                    with self.subTest(grader=path, command=command):
                        self.assertNotRegex(call("Bash", command=command), found)


if __name__ == "__main__":
    unittest.main()
