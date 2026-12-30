"""A no gives the error where the folder of goes can be listed but not opened. A go in it stays, and counts once the folder can be opened again. features/typed_go.md, Taking a go back."""

import isolation  # noqa: F401
import json
import unittest
from unittest import mock

import test_decision_number_go as base
from workshop.features import question_guard
from workshop.store import Store


class UnreadGoesFolder(base.Decisions):
    def test_a_no_never_hides_that_the_goes_cannot_be_read(self):
        self.gate()
        self.type("approve #1")
        [go] = self.files()
        real_stat, real_read, folder = type(go).stat, Store.read, go.parent

        def stat(path, **more):
            if path.parent == folder:
                raise PermissionError(13, "Permission denied", str(path))
            return real_stat(path, **more)

        def read(store, file):
            if file.startswith(f"{question_guard.GOES}/"):
                raise PermissionError(13, "Permission denied", file)
            return real_read(store, file)

        for text in ("stop", "no #1", f"no {self.number('1')}"):
            with self.subTest(text):
                with mock.patch.object(type(go), "stat", stat), mock.patch.object(Store, "read", read), mock.patch.object(type(go), "unlink", side_effect=PermissionError(13, "Permission denied")):
                    said = self.told(text)
                self.assertTrue(go.exists())
                self.assertIn("Permission denied", said)

    def told(self, text):
        """The reply alone, as a file that can't be read can also be named on stderr."""
        with mock.patch.object(self, "run_main", side_effect=lambda *argv: (*type(self).run_main(self, *argv)[:2], "")):
            return self.type(text)


if __name__ == "__main__":
    unittest.main()
