"""An applied diff that a yes couldn't move out of `protected-edit.md` is never read as a new ask, nor as one that was turned down."""
import isolation  # noqa: F401

import unittest
from unittest import mock

import test_protected_edit
from test_protected_edit import GOOD, SETTINGS, edit
from workshop.features import protected_edit

FITS_TWICE = edit(f"--- a/{SETTINGS}\n+++ b/{SETTINGS}\n@@ -1,6 +1,7 @@\n x\n x\n x\n+x\n x\n x\n x\n", SETTINGS)


class LeftBehind(test_protected_edit.Edits):
    def left(self, text=GOOD, logged=False):
        """A yes in a run folder where nothing can be moved, and the answer can still be written."""
        digest = self.ask(text).edit_digest
        if logged:
            with mock.patch.object(protected_edit, "_keep_applied", side_effect=KeyboardInterrupt), self.assertRaises(KeyboardInterrupt):
                self.command(digest)
        folder = self.kept()
        (self.records() / "answers.md").write_text("An earlier answer\n")
        folder.chmod(0o500)
        self.addCleanup(folder.chmod, 0o700)
        self.assertEqual(self.command(digest)[0], 0)
        folder.chmod(0o700)
        run = self.now_run()
        self.assertEqual((run.stands, len(self.events("protected_edit_applied"))), ("working", 1))
        return run

    def heard(self):
        return "\n".join(path.read_text() for path in self.kept().glob("prompt-*.md")) + self.told()

    def test_an_applied_diff_left_in_the_run_folder_is_not_turned_down_later(self):
        for logged in (False, True):
            with self.subTest("a second yes, cut off after the log" if logged else "a first yes"):
                self.setUp()
                run = self.left(logged=logged)
                self.assertEqual(self.text(), '{"a": 1}\n')
                run = self.finish_agent(run, run.step_agent or run.agent, "build")
                self.assertNotIn("was not applied", self.told())
                self.assertFalse((self.kept() / "refused-edit.md").exists())
                self.assertEqual(run.current["id"], "polish")

    def test_a_diff_that_fits_twice_is_not_shown_for_a_second_yes(self):
        for logged in (False, True):
            with self.subTest("a second yes, cut off after the log" if logged else "a first yes"):
                self.setUp()
                self.put(SETTINGS, "x\n" * 8)
                run = self.left(FITS_TWICE, logged=logged)
                self.assertEqual(self.text(), "x\n" * 9)
                run = self.finish_agent(run, run.step_agent or run.agent, "build")
                self.assertEqual((run.stands, run.edit_digest, run.current["id"]), ("working", "", "polish"))
                self.assertFalse((self.kept() / "refused-edit.md").exists())

    def test_a_stop_after_the_yes_does_not_turn_it_down(self):
        for name, go in (("an answer", lambda run: self.engine.answer(run, "Go on")), ("a retry with a note", lambda run: self.engine.retry(run, "Go on"))):
            with self.subTest(name):
                self.setUp()
                run = self.stop_gone(self.left())
                self.assertEqual(run.stands, "stop")
                go(run)
                self.assertNotIn("was not applied", self.heard())
                self.assertFalse((self.kept() / "refused-edit.md").exists())

    def test_the_same_diff_sent_again_by_the_agent_still_asks(self):
        """This one passes without the fix. It holds the fix to a file left behind, so no ask is lost."""
        self.put(SETTINGS, "x\n" * 8)
        self.ask(FITS_TWICE)
        self.assertEqual(self.yes()[0], 0)
        self.assertFalse((self.kept() / "protected-edit.md").exists())
        run = self.ask(FITS_TWICE)
        self.assertEqual((run.stands, bool(run.edit_digest)), ("wait", True))


if __name__ == "__main__":
    unittest.main()
