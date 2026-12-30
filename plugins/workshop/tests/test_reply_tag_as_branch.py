import isolation  # noqa: F401
import unittest

import test_reply_pushes as pushes


class TagNamedAsTheBranch(pushes.OnRealGit):
    def fix(self):
        super().fix()
        pushes.git(self.work, "tag", "origin/workshop/7", "HEAD")

    def test_a_tag_named_as_the_branch_still_lets_the_fix_be_pushed(self):
        run = self.finish(self.repo)
        self.assertEqual(self.on_origin(), self.head(), run.reason)


for name in [name for name in dir(pushes.OnRealGit) if name.startswith("test_")]:
    setattr(TagNamedAsTheBranch, name, None)


if __name__ == "__main__":
    unittest.main()
