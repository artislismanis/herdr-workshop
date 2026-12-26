"""The option a plan is built on still approves its gate where its words are the gate's own yes: docs/reference/commands.md, How typed words pick an option."""

import isolation  # noqa: F401
import unittest

import test_send_to
from test_retry_hooks_person import TERMINAL


class SameYes(test_send_to.Sends):
    def test_an_option_worded_as_the_yes_of_the_gate_approves_it(self):
        for command, said in (("approve", "Start building"), ("decide", "1")):
            with self.subTest(command=command, said=said):
                self.setUp()
                self.at("approve", "wait", "gated", reason="Accept it?")
                card = test_send_to.CARD.format("the total", "Built on: 1\n").replace("Fix the total now.", "Start building")
                (self.kept() / "tasks.md").write_text(f"## Decision\n\n{card}\nVERDICT: READY\n", encoding="utf-8")
                code, _, err = self.run_main(command, self.number() if command == "decide" else "repo/DE-1", said, **TERMINAL)
                self.assertEqual((code, self.engine.store.find("repo/DE-1").current["id"]), (0, "build"), err)


for name in [name for name in dir(test_send_to.Sends) if name.startswith("test_")]:
    setattr(SameYes, name, None)  # its tests run in test_send_to.py


if __name__ == "__main__":
    unittest.main()
