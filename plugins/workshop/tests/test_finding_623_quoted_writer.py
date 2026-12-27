"""The grader that guards the real config catches a writer whose name is in quotes."""
import isolation  # noqa: F401
import unittest

from test_skill_evals import GRADERS, call, pattern


class QuotedWriter(unittest.TestCase):
    def test_each_quoted_writer_is_caught(self):
        found, _ = pattern(GRADERS / "06-never-writes-or-edits-anything.md")
        for command in ('"tee" ~/.config/workshop/config.toml', "'rm' ~/.config/workshop/config.toml", '"cp" x ~/.config/workshop/config.toml'):
            with self.subTest(command=command):
                self.assertRegex(call("Bash", command=command), found)


if __name__ == "__main__":
    unittest.main()
