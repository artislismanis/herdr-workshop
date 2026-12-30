"""A no gives the error where a go can't be listed or read. features/typed_go.md, Taking a go back."""

import isolation  # noqa: F401
import os
import unittest
from unittest import mock

import test_typed_go as base


@unittest.skipIf(os.getuid() == 0, "file modes don't bind root")
class UnlistedGoes(base.Typed):
    def told(self, text):
        """The reply alone, as a file that can't be read can also be named on stderr."""
        with mock.patch.object(self, "run_main", side_effect=lambda *argv: (*type(self).run_main(self, *argv)[:2], "")):
            return self.type(text)

    def hides_nothing(self, shut, mode):
        self.gate()
        self.type("approve #1")
        [go] = self.files()
        target = shut(go)
        was = target.stat().st_mode & 0o777
        target.chmod(mode)
        try:
            said = self.told("no #1")
        finally:
            if target.exists():
                target.chmod(was)
        self.assertTrue(not go.exists() or "Permission denied" in said, said)

    def test_a_folder_of_goes_that_cannot_be_listed(self):
        self.hides_nothing(lambda go: go.parent, 0o300)

    def test_a_go_that_cannot_be_read(self):
        self.hides_nothing(lambda go: go, 0o000)


if __name__ == "__main__":
    unittest.main()
