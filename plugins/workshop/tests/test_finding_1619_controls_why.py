"""The page on controls says which free text goes to the store: plugins/workshop/workshop/features/otel.md."""

import isolation  # noqa: F401
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from workshop.features import verdict  # noqa: E402


class Controls(unittest.TestCase):
    def test_the_audit_trail_names_the_free_text_that_goes_out(self):
        self.assertTrue(verdict.EVENTS["trial_verdict"].optional["why"].mark)  # so it does go out
        page = (Path(__file__).resolve().parents[3] / "docs/explanation/controls.md").read_text(encoding="utf-8")
        sent = next(part for part in page.split("\n\n") if "telemetry store" in part)
        self.assertIn("`why`", sent)
