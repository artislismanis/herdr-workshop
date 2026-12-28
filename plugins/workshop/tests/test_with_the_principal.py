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
from workshop import owners, transcripts  # noqa: E402
from workshop.engine_base import DROPPED, MERGING, VERDICTS  # noqa: E402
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

    def beside(self, draft, fix, chat, dropped=False):
        """A work item with its PR and a CI fix on it, each with the owner it has while a chat runs, or `none` where it asks nothing."""
        self.repo_extra = "without_me = { merge = ['M-low'] }"
        self.setUp()
        if chat:
            self.chat()
        if dropped:
            self.delivery("9", 9, "low", False)
            self.store.write(DROPPED, {world.url(9): {"why": "a check failed"}})
        elif draft == "none":
            self.add("9", stands="working", pr=world.url(9))
            self.pr(9, mine=True, state="draft")
        else:
            self.delivery("9", 9, {"person": "high", "principal": "low"}[draft], True)
        asks_ = {"none": {"stands": "working"}, "person": MINE["a login"], "principal": THEIRS["a failed step"]}[fix]
        self.add("ci-9", pr=world.url(9), fixing=True, **asks_)

    def counts(self):
        """The count of the person and of the Principal, on the board, in `status`, in `needs-you` and on the page."""
        board, found, owned = self.board(), self.status_json(), [d["owner"] for d in self.decisions()]
        self.cli("page")
        parts = dict(part.split("\n", 1) for part in (self.root / "page.md").read_text(encoding="utf-8").split("\n## ")[1:])
        return {
            "board": tuple(len(self.refs(board, title)) for title in ("Needs you", PRINCIPALS)),
            "status": (found["needs_you"], found["with_principal"]),
            "needs-you": (owned.count("person"), owned.count("principal")),
            "page": tuple(len(re.findall(r"(?m)^- \*\*\d+\.\*\* ", parts.get(title, ""))) for title in ("Needs you", PRINCIPALS)),
        }

    def test_each_open_decision_of_a_work_item_has_a_row_and_every_list_the_same_counts(self):
        for draft in ("none", "person", "principal"):
            for fix in ("none", "person", "principal"):
                for chat in (True, False):
                    with self.subTest(draft=draft, fix=fix, chat=chat):
                        self.beside(draft, fix, chat)
                        owned = [owner if chat else "person" for owner in (draft, fix) if owner != "none"]
                        wanted = (owned.count("person"), owned.count("principal"))
                        self.assertEqual(self.counts(), dict.fromkeys(("board", "status", "needs-you", "page"), wanted))
                        rows = self.refs(self.board(), "Needs you") + self.refs(self.board(), PRINCIPALS)
                        self.assertEqual(set(rows), {("r", key) for key, owner in (("9", draft), ("ci-9", fix)) if owner != "none"})

    def test_a_dropped_go_beside_a_stopped_fix_has_a_row_of_its_own(self):
        for fix in ("person", "principal"):
            for chat in (True, False):
                with self.subTest(fix=fix, chat=chat):
                    self.beside("", fix, chat, dropped=True)
                    theirs = int(chat and fix == "principal")
                    self.assertEqual(self.counts(), dict.fromkeys(("board", "status", "needs-you", "page"), (2 - theirs, theirs)))
                    board = self.board()
                    self.assertIn(("#pr", world.url(9)), self.refs(board, "Needs you"))
                    self.assertEqual(board.run_of(("#pr", world.url(9))).key, "9", "its keys never act on the fix")
                    keys = [key for _, _, key in board.stops(0)]
                    self.assertEqual(len(keys), len(set(keys)), "`a` and `D` open each card once")

    def test_a_dropped_go_waits_for_nobody_while_a_fix_is_at_work(self):
        for stopped in (False, True):
            for chat in (True, False):
                with self.subTest(stopped=stopped, chat=chat):
                    self.beside("", "none", chat, dropped=True)
                    if stopped:
                        self.change("9", stands="stop", step=1, **{name: MINE["a login"][name] for name in ("reason", "reason_code")})
                    self.assertEqual(self.counts(), dict.fromkeys(("board", "status", "needs-you", "page"), (int(stopped), 0)))
                    [why] = [one["owner_why"] for one in self.decisions() if one["owner"] == "none"]
                    self.assertEqual(why, "ci-9 is at work on it.")

    def test_status_changes_no_file_and_takes_no_lock(self):
        self.beside("person", "principal", True)
        files = lambda: {path: path.read_bytes() for path in self.root.rglob("*") if path.is_file()}
        before = files()
        found = self.status_json()
        self.assertEqual((found["needs_you"], found["with_principal"]), (1, 1))
        self.assertEqual(files(), before)
        self.assertNotIn(self.root / asks.LOCK, before)

    def test_the_title_card_and_keys_of_a_row_are_those_of_the_run_that_asks(self):
        self.beside("person", "principal", True)
        board = self.board()
        numbers = {d["ref"]: d["number"] for d in self.decisions()}
        for key, title, marked in (("9", "Needs you", False), ("ci-9", PRINCIPALS, True)):
            with self.subTest(key=key):
                [line] = self.section(self.listing(board, world.DELIVERY), title)
                self.assertEqual(line.ref, ("r", key))
                self.assertEqual("[ci]" in line.text, marked)
                self.assertRegex(line.text, rf"^ +{numbers[f'r/{key}']} ")
                self.assertEqual((board.standing().row_of(line.ref).asked.run.key, board.run_of(line.ref).key), (key, key))

    def test_z_puts_aside_one_decision_even_as_its_row_splits_and_joins(self):
        for choice in (world.AN_HOUR, world.CHANGES):
            with self.subTest(choice=choice):
                self.beside("person", "none", True)
                self.snooze(self.board(), world.DELIVERY, ("r", "9"), choice)
                self.assertEqual(self.refs(self.board(), "Needs you"), [])
                self.change("ci-9", **MINE["a login"])
                self.assertEqual(self.refs(self.board(), "Needs you"), [("r", "ci-9")])
                self.snooze(self.board(), world.DELIVERY, ("r", "ci-9"), choice)
                self.assertEqual(self.refs(self.board(), "Needs you"), [])
                board = self.board()
                board.snooze(("r", "ci-9"), "wake")
                self.assertEqual(self.refs(board, "Needs you"), [("r", "ci-9")])
                self.change("ci-9", stands="working")
                self.assertEqual(self.refs(self.board(), "Needs you"), [])

    def test_a_snoozed_merge_never_hides_a_fix_that_stops_on_its_pr(self):
        for choice in ("hour", "change"):
            with self.subTest(choice=choice):
                self.setUp()
                self.chat()
                self.delivery("9", 9, "low", False)
                self.store.write(DROPPED, {world.url(9): {"why": "a check failed"}})
                self.board().snooze(("#pr", world.url(9)), choice)
                self.assertEqual(self.refs(self.board(), "Needs you"), [])
                self.add("ci-9", pr=world.url(9), fixing=True, **MINE["a login"])
                self.assertEqual(self.refs(self.board(), "Needs you"), [("r", "ci-9")])

    def test_a_dropped_go_says_merge_where_no_rule_rates_the_pr(self):
        for chat in (True, False):
            with self.subTest(chat=chat):
                self.setUp()
                self.pr(9, move="others", mine=True, state="needs review")
                self.store.write(DROPPED, {world.url(9): {"why": "a check failed"}})
                if chat:
                    self.chat()
                [line] = self.section(self.listing(self.board(), world.REVIEW), "Needs you")
                self.assertIn(" merge ", line.text)
                self.assertEqual("Saved files" in line.text, chat)

    def test_a_row_with_the_principal_says_why(self):
        self.add("1", **THEIRS["a failed step"])
        self.chat()
        [line] = self.section(self.listing(self.board(), world.DELIVERY), PRINCIPALS)
        self.assertIn("The Principal can deal with", line.text)

    def test_the_open_detail_of_a_row_with_no_known_owner_has_the_whole_reason(self):
        self.add("1", stands="stop", reason=f"Something odd. {'x' * 80}")
        self.pr(8, mine=True, state="draft")
        self.pr(9, move="others", mine=True, state="needs review")
        self.store.write(DROPPED, {world.url(9): {"why": "a check failed"}})
        self.chat()
        board = self.board()
        for ref, why in ((("r", "1"), owners.NO_RULE), (("#pr", world.url(8)), owners.NO_RULE), (("#pr", world.url(9)), owners.NO_RUN)):
            for width in (40, 90, 100, 120, 160):
                with self.subTest(ref=ref, width=width):
                    shown = " ".join(" ".join(line.text for line in board.detail(ref, width)).split())
                    self.assertEqual(shown.count(f"Needs you: {why}"), 1)

    def test_the_list_for_the_night_has_the_items_of_the_principal_apart(self):
        self.add("1", **MINE["a login"])
        self.add("2", **THEIRS["a failed step"])
        self.assertNotIn(PRINCIPALS, self.cli("needs-you", "--tonight")[1])
        self.chat()
        mine, theirs = self.cli("needs-you", "--tonight")[1].partition("Will wait on you:")[0].split(f"{PRINCIPALS}:")
        self.assertIn("Waits on you now:", mine)
        self.assertEqual(["r/1" in mine, "r/2" in mine, "r/1" in theirs, "r/2" in theirs], [True, False, False, True])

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

    def test_status_gives_no_count_where_it_cant_read_the_whole_list(self):
        self.add("1", stands="working")
        file = self.root / asks.STATE
        for row in ("text", {"since": ""}, {"number": 1, "since": "", "card": {"ask": 3}}):
            with self.subTest(row=row):
                file.write_text(json.dumps({"rows": {"lead|1": row}}), encoding="utf-8")
                self.no_counts(file)
        for target in (self.root / "gone", file):
            with self.subTest(target=target.name):
                file.unlink()
                file.symlink_to(target)
                self.no_counts(file)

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
