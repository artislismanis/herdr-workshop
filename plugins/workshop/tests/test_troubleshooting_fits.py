"""The entry for a failed stop in docs/how-to/troubleshooting.md gives only commands that stop takes."""

import isolation  # noqa: F401
import re
import tomllib
import unittest
from pathlib import Path
from types import SimpleNamespace

from workshop import stops
from workshop.engine_base import route_code

PLUGIN = Path(__file__).resolve().parents[1]
PAGE = PLUGIN.parents[1] / "docs/how-to/troubleshooting.md"


class Fits(unittest.TestCase):
    def test_an_app_that_could_not_run_gets_a_command_that_fits(self):
        step = tomllib.loads((PLUGIN / "steps.toml").read_text(encoding="utf-8"))["step"]["evidence"] | {"id": "evidence"}
        run = SimpleNamespace(stands="stop", current=step, over_budget=False, code_before_hold="", reason_code=route_code(step, "COULD_NOT_RUN"), phase="")
        fitting = set(stops.FITS[stops.kind(run)])
        quoting = [part for part in re.split(r"\n\n|\n(?=- )", PAGE.read_text(encoding="utf-8")) if "The app couldn't be run" in part]
        self.assertTrue(quoting)
        for part in quoting:
            said = set(re.findall(r"`workshop ([a-z-]+)", part))
            self.assertTrue(said & fitting, part)
            self.assertEqual(said & set(stops.TAKES) - fitting, set(), part)


if __name__ == "__main__":
    unittest.main()
