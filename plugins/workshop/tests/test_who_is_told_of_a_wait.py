"""The owner of a wait on the board is the one workshop tells: features/principal_wait.md, Who is told of a wait."""

import isolation  # noqa: F401
import os
import re
import sys
import unittest
from functools import partial
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import test_principal_settles as settles  # noqa: E402
from fakes import Case  # noqa: E402
from workshop import owners, reason_codes, stops, transcripts  # noqa: E402
from workshop.features import asks, principal_wait  # noqa: E402

QUESTION = "Ask: Which table?\nWhy now: Two could hold it.\nOption 1: The old one.\nRecommendation: 1, it is there."
GATE = {"id": "approve", "stage": "Plan", "kind": "gate", "report": "tasks", "go": "Go", "change": "Change"}


def told(case, run, noted):
    """Whether a notice went to the desktop, and what the wait says to the Principal and to a Lead."""
    [event] = [e for e in case.engine.store.history() if e.get("held_as", e["type"]) == "wait"]
    return bool(case.tools.notes[noted:]), principal_wait.told_of(case.engine, event), principal_wait.told_of(case.engine, event, True)


def chat_wait(engine, began=None, ended=None):
    """Saves the record of a `workshop wait` of the Principal: one that runs, or one `ended` seconds ago."""
    state = {"pid": os.getpid(), "began": began or transcripts.started(os.getpid())}
    engine.store.write("wait-principal.json", state | ({} if ended is None else {"ended": engine.clock() - ended}))


class Told(Case):
    def waits(self, code, at_gate=False, wait=chat_wait, **fields):
        self.setUp()
        wait(self.engine)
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

    def test_only_a_wait_at_work_keeps_the_notice_from_your_desktop(self):
        gone = partial(chat_wait, began="a process that has gone")
        cases = {
            "no chat": (False, chat_wait, True),
            "an unused chat": (True, lambda engine: None, True),
            "a wait that runs": (True, chat_wait, False),
            "a wait that ended moments ago": (True, partial(gone, ended=1), False),
            "a wait that ended a while ago": (True, partial(gone, ended=principal_wait.EVERY), True),
            "a wait that was killed": (True, gone, True),
            "a record that can't be read": (True, lambda engine: engine.store.state_path("wait-principal.json").write_text("{", encoding="utf-8"), True),
        }
        for name, (live, wait, noticed) in cases.items():
            with self.subTest(name), mock.patch.object(owners, "principal_live", return_value=live):
                self.assertEqual(self.waits("question", wait=wait)[1], noticed)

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
            for live, waiting in ((True, True), (True, False), (False, True)):
                with self.subTest(risk=risk, live=live, waiting=waiting), mock.patch.object(owners, "principal_live", return_value=live):
                    self.setUp()
                    if waiting:
                        chat_wait(self.engine)
                    self.risk = risk
                    run = self.at_release()
                    _, said, lead = told(self, run, 0)
                    yours = not (live and risk == "low")
                    self.assertEqual("Workshop: 7 needs you" in self.tools.notes, yours or not waiting)
                    self.assertEqual(("waits for the person" in said, "workshop prove r/7" in said), (yours, not yours))
                    self.assertEqual(lead, said if yours else "")


if __name__ == "__main__":
    unittest.main()
