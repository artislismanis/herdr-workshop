"""A second yes finishes the edit whatever has taken the place of `protected-edit.md`."""
import isolation  # noqa: F401

import unittest
from unittest import mock

import test_protected_edit
from workshop.features import protected_edit


class Unreadable(test_protected_edit.Edits):
    def test_a_second_yes_finishes_where_the_agents_file_cannot_be_read(self):
        for name in ("a folder", "no leave to read"):
            with self.subTest(name):
                self.setUp()
                digest = self.ask().edit_digest
                with mock.patch.object(protected_edit, "_write", side_effect=KeyboardInterrupt), self.assertRaises(KeyboardInterrupt):
                    self.command(digest)
                file = self.kept() / "protected-edit.md"
                file.unlink()
                if name == "a folder":
                    file.mkdir()
                else:
                    file.write_text("another diff")
                    file.chmod(0)
                self.assertEqual(self.command(digest)[0], 0)
                self.assertEqual((self.kept() / "protected-edit-1.md").read_text(), test_protected_edit.GOOD)
                self.assertEqual((self.now_run().stands, len(self.events("protected_edit_applied"))), ("working", 1))


if __name__ == "__main__":
    unittest.main()
