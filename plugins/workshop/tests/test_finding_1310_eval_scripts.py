"""The scripts that build eval fixtures render with the new pipeline names: docs/reference/pipelines.md, Pipelines."""

import isolation  # noqa: F401
import re
import unittest
from pathlib import Path

EVALS = Path(__file__).resolve().parents[1] / "evals"


class EvalScripts(unittest.TestCase):
    def test_no_fixture_renders_an_old_pipeline(self):
        old = [f"{script.relative_to(EVALS)}:{number}" for script in sorted(EVALS.rglob("*.sh")) for number, line in enumerate(script.read_text(encoding="utf-8").splitlines(), 1) if re.match(r"\s*render\s.*\sticket(-solo)?\s*$", line)]
        self.assertEqual(old, [])


if __name__ == "__main__":
    unittest.main()
