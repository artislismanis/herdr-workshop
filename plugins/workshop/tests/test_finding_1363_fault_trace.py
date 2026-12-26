"""A fault in the check stops no call, and leaves a trace."""

import isolation  # noqa: F401
import contextlib
import io
import sys
import unittest
from pathlib import Path
from unittest import mock

PLUGIN = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PLUGIN))

from workshop import short_paths  # noqa: E402


class Finding(unittest.TestCase):
    def test_a_fault_leaves_a_trace_on_stderr(self):
        seen = io.StringIO()
        with mock.patch("workshop.short_paths._walk", side_effect=KeyError("fault")), contextlib.redirect_stderr(seen):
            self.assertEqual(short_paths.message({"tool_input": {"command": "cd /w && rm f"}, "cwd": "/start"}), "")
        self.assertTrue(seen.getvalue())


if __name__ == "__main__":
    unittest.main()
