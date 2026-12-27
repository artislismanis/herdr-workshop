"""The gh commands of the first work item in set-up-workshop name where they run."""
import isolation  # noqa: F401
import re
import unittest

from test_set_up_skill import code, section


class WorkItemRepo(unittest.TestCase):
    def test_each_gh_command_names_the_repo(self):
        lines = code(section("5. First work item"))
        commands = [line.strip() for line in lines if re.match(r"\s*gh (issue|label) ", line)]
        self.assertTrue(commands)
        moved = any(re.match(r"\s*cd ", line) for line in lines)
        self.assertEqual([line for line in commands if not moved and not re.search(r"(?<!\S)(-R|--repo)[ =]", line)], [])
