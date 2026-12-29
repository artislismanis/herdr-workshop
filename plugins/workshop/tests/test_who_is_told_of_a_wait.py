"""The owner of a wait on the board is the one workshop tells: features/principal_wait.md, Who is told of a wait."""

import isolation  # noqa: F401
import re
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import test_principal_settles as settles  # noqa: E402
from fakes import Case  # noqa: E402
from workshop import owners, reason_codes, stops  # noqa: E402
from workshop.features import asks, principal_wait  # noqa: E402

QUESTION = "Ask: Which table?\nWhy now: Two could hold it.\nOption 1: The old one.\nRecommendation: 1, it is there."
GATE = {"id": "approve", "stage": "Plan", "kind": "gate", "report": "tasks", "go": "Go", "change": "Change"}


def told(case, run, noted):
    """Whether a notice went to the desktop, and what the wait says to the Principal and to a Lead."""
    [event] = [e for e in case.engine.store.history() if e.get("held_as", e["type"]) == "wait"]
    return bool(case.tools.notes[noted:]), principal_wait.told_of(case.engine, event), principal_wait.told_of(case.engine, event, True)


class Told(Case):
    def waits(self, code, at_gate=False, **fields):
        self.setUp()
        run = self.start()
        if at_gate:
            run.pipeline["steps"].insert(run.step, dict(GATE))
        for name, value in fields.items():
            setattr(run, name, value)
        noted = len(self.tools.notes)
        self.engine._wait(run, QUESTION, code)
        self.engine.save(run)
        return run, *told(self, run, noted)

    def test_each_kind_of_wait_tells_its_owner_on_the_list_and_nobody_else(self):
        kinds = {code: {"code": code} for code in reason_codes.CODES}
        kinds |= {"a gate": {"code": "gate", "at_gate": True}, "a protected edit": {"code": "question", "edit_digest": "abc"}}
        seen = set()
        for name, fields in kinds.items():
            for live in (True, False):
                with self.subTest(name, live=live), mock.patch.object(owners, "principal_live", return_value=live):
                    run, notice, said, lead = self.waits(**fields)
                    [one] = asks.listing(self.engine, {"repos": {}})
                    seen.add((one.owner, live))
                    yours = one.owner == "person"
                    self.assertEqual((notice, "waits for you to settle" in said), (yours, not yours))
                    self.assertEqual("waits for the person" in said, yours)
                    self.assertEqual(lead, said if yours else "")
                    if not yours:
                        commands = re.findall(r"`workshop ([\w-]+) repo/DE-1", said)
                        self.assertTrue(commands, said)
                        self.assertEqual([c for c in commands if not stops.fits(self.engine, run, c)], [])
        self.assertEqual(seen, {("person", True), ("person", False), ("principal", True)})

    def test_a_question_of_the_principal_names_the_command_that_answers_it(self):
        with mock.patch.object(owners, "principal_live", return_value=True):
            _, _, said, _ = self.waits("question")
        self.assertIn('repo/DE-1 waits for you to settle: "Ask: Which table?', said)
        self.assertTrue(said.endswith('Settle it with `workshop answer repo/DE-1 "<text>"`.'), said)


class Gate(unittest.TestCase):
    URL = settles.Gates.URL
    delivered, merged, setUp, write = settles.Gates.delivered, settles.Gates.merged, settles.Gates.setUp, settles.Gates.write
    at_release = settles.Gates.at_release

    def test_a_gate_the_principal_can_settle_tells_its_owner_and_nobody_else(self):
        for risk in ("low", "high"):
            for live in (True, False):
                with self.subTest(risk=risk, live=live), mock.patch.object(owners, "principal_live", return_value=live):
                    self.setUp()
                    self.risk = risk
                    run = self.at_release()
                    _, said, lead = told(self, run, 0)
                    yours = not (live and risk == "low")
                    self.assertEqual("Workshop: 7 needs you" in self.tools.notes, yours)
                    self.assertEqual(("waits for the person" in said, "workshop prove r/7" in said), (yours, not yours))
                    self.assertEqual(lead, said if yours else "")


if __name__ == "__main__":
    unittest.main()
