"""A header named in a step, with no key, hides nothing: features/question_guard.md."""

import isolation  # noqa: F401
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import test_gate_background  # noqa: E402


class KeyNamedInProse(test_gate_background.Background):
    def test_no_line_says_that_a_key_hides_steps(self):
        header = f"{'-' * 5}BEGIN PRIVATE KEY{'-' * 5}"
        setting = "API_TOKEN=" + "Zk3pQ9vL2mX8rT5wY1nB7cD4"
        build = f"## Release steps\n\n- Check the file starts with `{header}`.\n- Set {setting} on prod.\n- Restart.\n"
        found = self.steps(build)
        self.assertTrue(any(line.endswith(": Restart.") for line in found), len(found))
        self.assertFalse(any("private key with no end line" in line for line in found), "no line of the build is hidden by a key")


if __name__ == "__main__":
    unittest.main()
