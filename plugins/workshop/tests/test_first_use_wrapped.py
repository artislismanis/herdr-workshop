"""A path that ends in `workshop` must not hide an acting command from the hook: features/first_use.md."""

import isolation  # noqa: F401
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from workshop.features import first_use  # noqa: E402

CALLS = (
    "uv run --directory /code/workshop workshop retry r/5",
    "uv run --project /code/plugins/workshop python -m workshop retry r/5",
    "env -C /code/workshop workshop retry r/5",
)


class Wrapped(unittest.TestCase):
    def setUp(self):
        home = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(mock.patch.dict(os.environ, {"HOME": home, "XDG_STATE_HOME": str(Path(home) / "state")}))

    def test_each_is_stopped_at_its_first_use(self):
        for at, command in enumerate(CALLS):
            with self.subTest(command):
                said = first_use.message({"session_id": f"wrapped-{at}", "tool_input": {"command": command}})
                self.assertIn("Usage: workshop retry", said)


if __name__ == "__main__":
    unittest.main()
