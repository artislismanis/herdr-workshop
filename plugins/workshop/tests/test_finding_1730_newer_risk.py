"""A gate that the list gives as low risk, where GitHub has it as high. features/typed_go.md, A decision number has to be current."""

import isolation  # noqa: F401
import unittest

import test_decision_number_go as base


class NewerRisk(base.Decisions):
    def test_a_number_never_saves_a_go_past_a_newer_risk_in_silence(self):
        self.source.held = ["size-s", "risk-low"]
        self.stop("1", stands="wait", step=1, reason="Accept the plan?", cell="S-low")
        self.titled()
        number = self.number("1")
        self.assertIn("Risk: low.", self.run_main("needs-you")[1])
        self.source.held = ["size-s", "risk-high"]
        said = self.type(f"approve {number}")
        self.assertTrue("Run `" not in said or "high" in said, said)


if __name__ == "__main__":
    unittest.main()
