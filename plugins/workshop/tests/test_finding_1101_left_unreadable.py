"""An applied diff that a yes couldn't move is still known as applied where workshop can't read it for a while."""
import isolation  # noqa: F401

import unittest
from unittest import mock

import test_protected_edit
from test_protected_edit import SETTINGS, edit
from workshop.features import protected_edit

FITS_TWICE = edit(f"--- a/{SETTINGS}\n+++ b/{SETTINGS}\n@@ -1,6 +1,7 @@\n x\n x\n x\n+x\n x\n x\n x\n", SETTINGS)


class LeftUnreadable(test_protected_edit.Edits):
    def setUp(self):
        super().setUp()
        self.put(SETTINGS, "x\n" * 8)
        self.digest = self.ask(FITS_TWICE).edit_digest
        self.folder = self.kept()
        self.file = self.folder / "protected-edit.md"
        (self.records() / "answers.md").write_text("An earlier answer\n")
        self.addCleanup(self.folder.chmod, 0o700)

    def rights(self, folder, file):
        self.folder.chmod(0o700)
        self.file.chmod(file)
        self.folder.chmod(folder)

    def says_yes(self):
        self.assertEqual(self.command(self.digest)[0], 0)
        self.assertEqual((self.now_run().stands, self.text()), ("working", "x\n" * 9))

    def ends_turn(self):
        run = self.now_run()
        self.tools.statuses[run.step_agent or run.agent] = "idle"
        return self.engine.advance(run)

    def no_new_ask(self, run):
        self.assertEqual((run.edit_digest, len(self.events("protected_edit_applied"))), ("", 1))
        self.assertNotIn("was not applied", "\n".join(path.read_text() for path in self.folder.glob("prompt-*.md")) + self.told())
        self.assertFalse((self.folder / "refused-edit.md").exists())

    def test_one_that_cannot_be_read_as_the_turn_ends_is_not_turned_down(self):
        self.rights(0o500, 0o600)
        self.says_yes()
        self.rights(0o700, 0)
        (self.folder / "build.md").write_text("done\n")
        self.no_new_ask(self.ends_turn())

    def test_one_that_can_be_read_again_later_gets_no_second_card(self):
        self.rights(0o500, 0o600)
        self.says_yes()
        self.rights(0o700, 0)
        (self.folder / "build.md").write_text("done\n")
        self.rights(0o500, 0)
        run = self.ends_turn()
        self.rights(0o700, 0o600)
        if run.stands == "stop":
            run = self.engine.resume(self.now_run())
        self.no_new_ask(run)

    def test_one_that_could_not_be_read_at_a_second_yes_gets_no_second_card(self):
        with mock.patch.object(protected_edit, "_write", side_effect=KeyboardInterrupt), self.assertRaises(KeyboardInterrupt):
            self.command(self.digest)
        self.rights(0o500, 0)
        self.says_yes()
        self.rights(0o700, 0o600)
        (self.folder / "build.md").write_text("done\n")
        self.no_new_ask(self.ends_turn())


if __name__ == "__main__":
    unittest.main()
