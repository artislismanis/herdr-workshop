"""A second yes finishes the edit where `refused-edit.md` is a link that leads nowhere."""
import isolation  # noqa: F401

import unittest
from unittest import mock

import test_protected_edit
from workshop.features import protected_edit


class DeadLink(test_protected_edit.Edits):
    def test_a_second_yes_finishes_where_the_old_refused_diff_is_a_link_that_cannot_be_followed(self):
        for name in ("a dead link", "a link into a locked folder", "a link to itself"):
            with self.subTest(name):
                self.setUp()
                digest = self.ask().edit_digest
                with mock.patch.object(protected_edit, "_write", side_effect=KeyboardInterrupt), self.assertRaises(KeyboardInterrupt):
                    self.command(digest)
                file, aside = self.kept() / "protected-edit.md", self.kept() / "refused-edit.md"
                file.unlink()
                file.mkdir()
                if name == "a dead link":
                    aside.symlink_to(self.root / "nowhere")
                elif name == "a link to itself":
                    aside.symlink_to(aside)
                else:
                    locked = self.root / "locked"
                    locked.mkdir(0)
                    self.addCleanup(locked.chmod, 0o700)
                    aside.symlink_to(locked / "x")
                self.assertEqual(self.command(digest)[0], 0)
                self.assertEqual((self.kept() / "protected-edit-1.md").read_text(), test_protected_edit.GOOD)
                self.assertEqual((self.now_run().stands, len(self.events("protected_edit_applied"))), ("working", 1))


if __name__ == "__main__":
    unittest.main()
