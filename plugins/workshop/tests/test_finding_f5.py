"""Of two ties, the older comes first."""

import isolation  # noqa: F401
import json  # noqa: F401
import unittest
from unittest import mock

import test_asks as base
from cli_patch import cli_patch  # noqa: F401
from workshop.engine_base import drop_merge  # noqa: F401
from workshop.features import asks  # noqa: F401
from workshop.shell import ToolError  # noqa: F401


class Finding(unittest.TestCase):
    setUp, save, stop, pr = base.Listed.setUp, base.Listed.save, base.Listed.stop, base.Listed.pr
    run_main, listed, only, decided = base.Listed.run_main, base.Listed.listed, base.Listed.only, base.Listed.decided

    def test_the_older_of_two_ties_comes_first(self):
        run = self.save("5", stands="finished", reason="", pr="https://github.com/o/r/pull/5")
        with mock.patch("workshop.store.now", return_value="2026-11-01T00:00:00Z"):
            self.store.event(run, "step", step="verify", state="done")
        self.assertEqual(self.only()["ref"], "r/5")
        later = self.save("1", stands="finished", reason="", pr="https://github.com/o/r/pull/1")
        with mock.patch("workshop.store.now", return_value="2026-11-02T00:00:00Z"):
            self.store.event(later, "step", step="verify", state="done")
        self.assertEqual([one["ref"] for one in self.listed()], ["r/5", "r/1"])
