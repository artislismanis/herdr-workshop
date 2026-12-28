"""A commit made by hand can name a path with `..` in it, and `git log` gives that path back."""

import isolation  # noqa: F401
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from workshop import scanners


class ScanEscape(unittest.TestCase):
    def test_a_path_with_dots_writes_nothing_outside_the_scan_folder(self):
        with tempfile.TemporaryDirectory() as root:
            with mock.patch.object(tempfile, "tempdir", root):
                _, unknown = scanners.leaks([("../../../escaped/planted", {1: "planted"}), ("../../planted", {1: "planted"})])
            self.assertFalse((Path(root) / "escaped").exists())
            self.assertNotIn("couldn't copy", unknown)


if __name__ == "__main__":
    unittest.main()
