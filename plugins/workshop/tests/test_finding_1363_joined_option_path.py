"""The check names a short path that is joined to its option."""

import isolation  # noqa: F401
import sys
import unittest
from pathlib import Path

PLUGIN = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PLUGIN))

from workshop import short_paths  # noqa: E402


def said(command: str) -> str:
    return short_paths.message({"tool_input": {"command": command}, "cwd": "/start"})


class Finding(unittest.TestCase):
    def test_a_path_joined_to_its_option_gets_its_full_path(self):
        for command, full in (
            ("cd /w && cp -tout /w/a", "/w/out"),
            ("cd /w && cp --target-directory=out /w/a", "/w/out"),
            ("cd /w && mv --target-directory=out /w/a", "/w/out"),
            ("cd /w && sed --file=x.sed /w/f", "/w/x.sed"),
            ("cd /w && sed -fx.sed /w/f", "/w/x.sed"),
        ):
            with self.subTest(command=command):
                self.assertIn(full, said(command))

    def test_a_full_path_joined_to_its_option_passes(self):
        for command in ("cd /w && cp --target-directory=/w/out /w/a", "cd /w && sed --file=/w/x.sed /w/f"):
            with self.subTest(command=command):
                self.assertEqual(said(command), "")


if __name__ == "__main__":
    unittest.main()
