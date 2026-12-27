"""Each grader that forbids a command catches it with the script or the subcommand in quotes."""
import isolation  # noqa: F401
import unittest

from test_set_up_skill import CASES
from test_skill_evals import call, pattern

TIMER = ("one-capability/graders/02-never-turns-on-the-timer.md", "plugin-alone/graders/04-never-turns-on-the-timer.md")
INSTALL = ("fresh-machine/graders/03-runs-no-install.md", "plugin-alone/graders/01-runs-no-install.md", "second-repo/graders/03-runs-no-install.md")


class QuotedCommands(unittest.TestCase):
    def test_each_quoted_form_is_caught(self):
        for paths, commands in ((TIMER, ('workshop "schedule" 5m', "workshop 'schedule' 5m")),
                                (INSTALL, ("'./install.sh'", '"$PWD"/install.sh', "bash './install.sh'"))):
            for path in paths:
                found, _ = pattern(CASES / path)
                for command in commands:
                    with self.subTest(grader=path, command=command):
                        self.assertRegex(call("Bash", command=command), found)


if __name__ == "__main__":
    unittest.main()
