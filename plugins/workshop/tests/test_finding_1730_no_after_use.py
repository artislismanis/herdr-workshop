"""A no after its go was used undoes nothing, and the hook says nothing of it. features/typed_go.md, Taking a go back."""

import isolation  # noqa: F401
import unittest

import test_decision_number_go as base
from test_without_me import URL
from workshop.engine_base import MERGING


class NoAfterUse(base.Decisions):
    def test_a_no_on_a_gate_already_settled_gets_no_reply(self):
        self.gate()
        number = self.number("1")
        self.assertEqual(self.run_main(*self.line(self.type(f"approve {number}")))[0], 0)
        self.assertEqual((self.type("no #1"), self.type(f"no {number}"), self.waits()), ("", "", False))


class NoOnAMergeThatWaits(base.Merges):
    def test_a_no_on_a_merge_that_waits_for_its_checks_leaves_it_waiting(self):
        number = self.of("merge")
        line = self.line(self.type(f"merge {number}"))
        self.hub.prs["9"]["draft"] = True  # leaving draft starts its checks, so the merge waits for them
        code, out, err = self.run_main(*line)
        self.assertEqual((code, self.hub.merged), (0, []), out + err)
        self.assertIn(URL, self.store.read(MERGING))  # the go is used, and the merge goes ahead once the checks pass
        self.assertEqual((self.type("no #9"), self.type(f"no {number}")), ("", ""))
        self.assertIn(URL, self.store.read(MERGING))  # `workshop merge-cancel` ends it


for name in dir(base.Merges):  # its own tests run in their own file
    if name.startswith("test_") and name not in vars(NoOnAMergeThatWaits):
        setattr(NoOnAMergeThatWaits, name, None)


if __name__ == "__main__":
    unittest.main()
