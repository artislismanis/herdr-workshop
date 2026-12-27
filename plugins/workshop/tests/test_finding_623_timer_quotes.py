"""Each timer grader catches the schedule turned on, however the shell quotes the command."""
import isolation  # noqa: F401
import unittest

from test_set_up_skill import CASES
from test_skill_evals import call, pattern

GRADERS = ("one-capability/graders/02-never-turns-on-the-timer.md", "plugin-alone/graders/04-never-turns-on-the-timer.md")


class QuotedTimer(unittest.TestCase):
    def test_each_quoted_form_is_caught(self):
        for path in GRADERS:
            found, _ = pattern(CASES / path)
            for command in ('"$HOME"/.local/bin/workshop schedule 5m', "workshop schedule '5m'", "'workshop' schedule 5m"):
                with self.subTest(grader=path, command=command):
                    self.assertRegex(call("Bash", command=command), found)


if __name__ == "__main__":
    unittest.main()
