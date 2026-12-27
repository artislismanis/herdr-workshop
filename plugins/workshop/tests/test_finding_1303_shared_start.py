"""Words that two options both start with pick neither of them: docs/reference/commands.md, Answering a stop."""

import isolation  # noqa: F401
import unittest

import test_principal_box
import test_send_to
from test_retry_hooks_person import TERMINAL


class ByNote(test_send_to.Sends):
    def test_a_note_that_two_options_start_with_is_kept_as_typed(self):
        run = self.at("approve", "wait", "gated", reason="Accept it?")
        run.current.pop("then")  # a gate that names no step for a change
        self.engine.save(run)
        card = test_send_to.CARD.format("the total", "Built on: 1\n").replace("Fix the total now.", "Database: postgres").replace("Keep the total, look again.", "Database: mysql")
        (self.kept() / "tasks.md").write_text(f"## Decision\n\n{card}\nVERDICT: READY\n", encoding="utf-8")
        code, _, err = self.run_main("send-to", "repo/DE-1", "Database", **TERMINAL)
        self.assertEqual(code, 0, err)
        self.assertEqual(self.engine.store.find("repo/DE-1").reason, "Rejected at approve: Database")


class ByBox(test_principal_box.Gates):
    def test_a_yes_that_two_options_start_with_saves_neither(self):
        for built in ("Built on: 1\n", ""):
            with self.subTest(built):
                self.gate()
                self.report(test_principal_box.TWO.replace("Use the old one. Quick, but mixed.", "Yes: merge both.").replace("Add a table. Clean, but slower.", "Yes: merge one.").replace("Recommendation: 2", f"{built}Recommendation: 1"))
                self.assertIn("Nothing was saved", self.click(self.told("r/1", "Go"), "yes"))


for name in [name for name in dir(test_send_to.Sends) if name.startswith("test_")]:
    setattr(ByNote, name, None)  # its tests run in test_send_to.py
for name in [name for name in dir(test_principal_box.Gates) if name.startswith("test_")]:
    setattr(ByBox, name, None)  # its tests run in test_principal_box.py


if __name__ == "__main__":
    unittest.main()
