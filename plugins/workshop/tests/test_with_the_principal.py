"""Needs you holds only what the person settles: docs/reference/board.md, Groups and tabs."""

import isolation  # noqa: F401
import json
import os
import random
import re
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import board_acceptance_world as world  # noqa: E402
from workshop import transcripts  # noqa: E402
from workshop.engine_base import MERGING, VERDICTS  # noqa: E402
from workshop.features import asks, release_steps  # noqa: E402

PRINCIPALS = "With the Principal"
MINE = {
    "a gate that takes a click": {"stands": "wait", "step": 0, "pipeline": {"name": "delivery", "steps": [{"id": "approve", "stage": "Plan", "kind": "gate", "report": "plan", "go": "Go", "change": "Change"}]}},
    "a login": {"stands": "stop", "reason": "login: preflight failed.", "reason_code": "failed"},
    "a missed aim": {"stands": "stop", "reason": f"{release_steps.AIM_MISSED} See x.", "reason_code": "failed"},
    "a stop with no reason code": {"stands": "stop", "reason": "Something odd."},
}
THEIRS = {"a failed step": {"stands": "stop", "reason": "The verify step failed.", "reason_code": "failed"}}
THEIR_GATE = {"gate_read": {"step": "release", "unread": "", "by_you": False, "high": "", "risk": "low", "opened": "low"}}


class Settles(world.World):
    extra = "[operator]\nact = ['merge', 'merge-finished']"
    repo_extra = "without_me = { merge = ['M-low', 'M-high'] }"

    def setUp(self):
        super().setUp()
        self.sessions = self.tmp / "claude" / "sessions"
        self.sessions.mkdir(parents=True)
        env = mock.patch.dict(os.environ, {"CLAUDE_CONFIG_DIR": str(self.tmp / "claude")})
        env.start()
        self.addCleanup(env.stop)

    def chat(self):
        (self.sessions / "1.json").write_text(json.dumps({"pid": os.getpid(), "procStart": transcripts.started(os.getpid()), "sessionId": "s", "cwd": str(self.root / "principal")}), encoding="utf-8")

    def decisions(self):
        return json.loads(self.cli("needs-you", "--json")[1])["decisions"]

    def refs(self, board, title):
        found = []
        for tab in range(len(world.TABS)):
            found += [ref for ref in self.under(self.listing(board, tab), title) if ref not in found]
        return found

    def delivery(self, key, number, risk, draft, **pr):
        self.add(key, stands="finished", step=world.STEPS, pr=world.url(number), opened=not draft, cell=f"M-{risk}")
        self.log(key, "profiled", 5, cell=f"M-{risk}", size="M", sized_by="label", risk=risk, rated_by="label", decided="workshop", floor="")
        self.pr(number, mine=True, state="draft" if draft else "approved", **pr)

    def waiting_its_turn(self, number):
        self.store.write(MERGING, {world.url(number): {"tick": True, "head": "", "since": self.now}})
        self.store.write(VERDICTS, {"at": self.now, "prs": {world.url(number): {"kind": "wait", "why": "#5 merges first"}}, "cells": {}})

    def test_with_a_chat_each_item_is_under_the_group_of_its_owner(self):
        for n, fields in enumerate([*MINE.values(), *THEIRS.values()], 1):
            self.add(str(n), **fields)
        self.chat()
        board = self.board()
        mine = {("r", str(n)) for n in range(1, len(MINE) + 1)}
        self.assertEqual(set(self.refs(board, "Needs you")), mine)
        self.assertEqual(self.refs(board, PRINCIPALS), [("r", str(len(MINE) + 1))])
        self.assertEqual(sorted(d["owner"] for d in self.decisions()), ["person"] * len(MINE) + ["principal"])
        self.assertEqual([board.standing().sidebar(run) for run in self.store.all() if run.key == str(len(MINE) + 1)], ["principal"])
        shown = "\n".join(line.text for line in self.listing(board, world.OPERATE) + self.listing(board, world.DELIVERY))
        self.assertIn(f"{PRINCIPALS} 1", shown)
        self.assertIn("No rule gives it", shown)
        card = self.tmp / "card.md"
        card.write_text("Ask: Which table?\nWhy now: Two could hold it.\nOption 1: The old one.\nOption 2: A new one.\nRecommendation: 2, it is apart.\nHolds up: r/1 waits.\n", encoding="utf-8")
        self.cli("ask", str(card))
        board.reload()
        self.assertEqual(len(self.refs(board, "Needs you")), len(MINE) + 1)

    def test_with_no_chat_the_principals_items_are_the_persons_and_the_board_says_why(self):
        self.add("1", **THEIRS["a failed step"])
        self.at_release("2", **THEIR_GATE)
        board = self.board()
        self.assertEqual(set(self.refs(board, "Needs you")), {("r", "1"), ("r", "2")})
        self.assertEqual(self.refs(board, PRINCIPALS), [])
        self.assertIn("no Principal chat runs", "\n".join(line.text for tab in range(len(world.TABS)) for line in self.listing(board, tab)))
        self.assertEqual({d["owner"] for d in self.decisions()}, {"person"})

    def test_the_board_the_page_the_reminder_and_status_give_one_count(self):
        self.add("1", **MINE["a login"])
        self.add("2", **THEIRS["a failed step"])
        self.at_release("3", **THEIR_GATE)
        self.chat()
        self.assertEqual(len(self.refs(self.look(), "Needs you")), 1)
        self.cli("page")
        page = (self.root / "page.md").read_text(encoding="utf-8")
        parts = dict(part.split("\n", 1) for part in page.split("\n## ")[1:])
        self.assertEqual([len(re.findall(r"(?m)^- \*\*\d+\.\*\* ", parts[title])) for title in ("Needs you", PRINCIPALS)], [1, 2])
        found = self.status_json()
        self.assertEqual((found["needs_you"], found["with_principal"]), (1, 2))
        mine, theirs = self.cli("needs-you")[1].split("With the Principal:")
        self.assertEqual(["r/1" in mine, "r/2" in mine, "r/2" in theirs, "r/3" in theirs], [True, False, True, True])
        self.now += 30 * world.HOUR
        self.chat()
        self.cli("sample")
        self.assertIn("1 waiting on you", "\n".join(self.tools.notes))

    def no_counts(self, check):
        out = self.cli("status")[1]
        self.assertIn("r/1", out)
        self.assertEqual([line for line in out.splitlines() if line.startswith("counts")], [f"counts   the counts of what waits can't be read, check {check}"])
        self.assertNotIn("needs you:", out)
        self.assertNotIn(f"{PRINCIPALS.lower()}:", out.lower())
        found = self.status_json()
        self.assertEqual((found["needs_you"], found["with_principal"]), (None, None))

    def test_status_says_the_counts_cant_be_read_and_never_counts_nothing(self):
        self.add("1", **MINE["a login"])
        file = self.root / asks.STATE
        for broken in ("", "{", "[]", '{"rows": []}'):
            with self.subTest(broken=broken):
                file.write_text(broken, encoding="utf-8")
                self.no_counts(file)
        file.unlink()
        with mock.patch.object(asks, "listing", side_effect=PermissionError(13, "Permission denied")):
            self.no_counts("workshop needs-you")

    def test_a_pr_that_nobody_can_merge_yet_is_not_under_needs_you(self):
        for draft in (True, False):
            for risk in ("low", "high"):
                for wait, said in (("turn", "#5 merges first"), ("checks", "checks are still running"), ("fix", "fixing its conflict")):
                    with self.subTest(draft=draft, risk=risk, wait=wait):
                        self.setUp()
                        self.chat()
                        self.delivery("9", 9, risk, draft, **({"checks": "PENDING"} if wait == "checks" else {}))
                        if wait == "turn":
                            self.waiting_its_turn(9)
                        if wait == "fix":
                            self.add("fix-9", stands="working", pr=world.url(9), fixing=True, resolving=True)
                        self.assertEqual(self.refs(self.board(), "Needs you"), [])
                        found = [d for d in self.decisions() if d["kind"] in ("draft", "merge")]
                        self.assertEqual([d["owner"] for d in found], ["none"] * len(found))
                        self.assertTrue(all(said in d["owner_why"] for d in found), found)

    def test_a_merge_the_ticks_stopped_on_goes_back_to_its_owner(self):
        self.chat()
        self.delivery("9", 9, "low", False)
        self.waiting_its_turn(9)
        board = self.board()
        self.assertEqual(self.refs(board, "Needs you") + self.refs(board, PRINCIPALS), [])
        self.now += 16 * 60
        board.reload()
        self.assertEqual(len(self.refs(board, "Needs you") + self.refs(board, PRINCIPALS)), 1)

    def test_an_open_board_moves_rows_when_a_chat_starts_and_ends(self):
        self.add("1", **THEIRS["a failed step"])
        board = self.board()
        self.assertEqual(self.refs(board, "Needs you"), [("r", "1")])
        self.chat()
        self.now += 61
        board.reload()
        self.assertEqual((self.refs(board, "Needs you"), self.refs(board, PRINCIPALS)), ([], [("r", "1")]))
        (self.sessions / "1.json").unlink()
        self.now += 61
        board.reload()
        self.assertEqual(self.refs(board, "Needs you"), [("r", "1")])

    def test_each_open_decision_is_in_one_group_and_its_owner_alone_picks_it(self):
        kinds = [*MINE.values(), *THEIRS.values(), {"stands": "working"}]
        for seed in range(20):
            with self.subTest(seed=seed):
                self.setUp()
                rng = random.Random(seed)
                for n in range(rng.randint(1, 6)):
                    self.add(str(n), **rng.choice(kinds), hold_reason=rng.choice(["", "", "later"]))
                chat = rng.random() < 0.6
                if chat:
                    self.chat()
                board = self.board()
                mine, theirs = self.refs(board, "Needs you"), self.refs(board, PRINCIPALS)
                self.assertFalse(set(mine) & set(theirs))
                for one in self.decisions():
                    ref = tuple(one["ref"].split("/"))
                    self.assertTrue(chat or one["owner"] != "principal", one)
                    self.assertEqual((ref in mine, ref in theirs), (one["owner"] == "person", one["owner"] == "principal"), one)


if __name__ == "__main__":
    unittest.main()
