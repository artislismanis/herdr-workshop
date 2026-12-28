"""A held PR with release steps is still a merge for you, with its key files named: features/key_files.md."""

import isolation  # noqa: F401
import unittest

import test_key_files


class Released(test_key_files.Keys):
    def test_needs_you_lists_a_held_pr_that_has_release_steps(self):
        self.snapshot()
        self.holds("CLAUDE.md")
        self.tools.pr["body"] = "## Release steps\n\n- Refresh it.\n"
        self.tick()
        merges = [one for one in self.listed() if one.kind == "merge"]
        self.assertEqual(len(merges), 1)
        self.assertIn("`CLAUDE.md`", merges[0].why_now[0])


for name in [name for name in dir(Released) if name.startswith("test_") and name not in Released.__dict__]:
    setattr(Released, name, None)  # its tests run in their own file


if __name__ == "__main__":
    unittest.main()
