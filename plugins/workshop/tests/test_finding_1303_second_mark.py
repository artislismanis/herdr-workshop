"""Words that two options both start with pick neither, wherever the colons and full stops of each option are: docs/reference/commands.md, How typed words pick an option."""

import isolation  # noqa: F401
import unittest

import test_principal_box
import test_send_to
from test_retry_hooks_person import TERMINAL

PAIRS = (  # the option the plan is built on, one that sends it back, and words both start with
    ("Database: postgres.", "Database: mysql. Cost: one more server.", "Database"),
    ("Use it. Quick: a day.", "Use it: slow. Cost: a week.", "Use it"),
)


class ByCommand(test_send_to.Sends):
    def test_words_that_two_options_start_with_approve_nothing(self):
        for yes, no, said in PAIRS:
            for command in ("approve", "decide"):
                with self.subTest(said=said, command=command):
                    self.setUp()
                    self.at("approve", "wait", "gated", reason="Accept it?")
                    card = test_send_to.CARD.format("the total", "Built on: 1\n").replace("Fix the total now.", yes).replace("Keep the total, look again.", no)
                    (self.kept() / "tasks.md").write_text(f"## Decision\n\n{card}\nVERDICT: READY\n", encoding="utf-8")
                    self.run_main(command, self.number() if command == "decide" else "repo/DE-1", said, **TERMINAL)
                    self.assertNotEqual(self.engine.store.find("repo/DE-1").current["id"], "build")


class ByBox(test_principal_box.Gates):
    def test_words_that_two_options_start_with_save_nothing(self):
        for yes, no, said in PAIRS:
            with self.subTest(said):
                self.gate()
                self.report(test_principal_box.TWO.replace("Use the old one. Quick, but mixed.", yes).replace("Add a table. Clean, but slower.", no).replace("Recommendation: 2", "Built on: 1\nRecommendation: 1"))
                self.assertIn("Nothing was saved", self.click(self.told("r/1", "Go"), said))
                self.assertEqual(self.files(), [])


for name in [name for name in dir(test_send_to.Sends) if name.startswith("test_")]:
    setattr(ByCommand, name, None)  # its tests run in test_send_to.py
for name in [name for name in dir(test_principal_box.Gates) if name.startswith("test_")]:
    setattr(ByBox, name, None)  # its tests run in test_principal_box.py


if __name__ == "__main__":
    unittest.main()
