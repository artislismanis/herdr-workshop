"""A no at a gate is one `sent_to` with a `note`, and old lines read the same: docs/reference/run-files.md, Two lines for one no in a move."""

import isolation  # noqa: F401
import json
import random
import sys
import tempfile
import unittest
from collections import Counter
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

sys.path[:0] = [str(Path(__file__).resolve().parents[1]), str(Path(__file__).resolve().parent)]

from fakes import Case  # noqa: E402
from test_move_state import moved_log  # noqa: E402
from test_own_rework import PLAN, REPORT  # noqa: E402
from workshop import learn, share, stats as stats_module  # noqa: E402
from workshop.events import came_back  # noqa: E402
from workshop.features import ladder, own_rework, week_figures  # noqa: E402
from workshop.pipeline import load  # noqa: E402
from workshop.stats import stats, stats_data  # noqa: E402
from workshop.store import read_jsonl, stamp  # noqa: E402

AT = "2026-11-10T12:00:00Z"


def line(minute, kind, key, **fields):
    return {"at": f"2026-11-10T12:{minute:02}:00Z", "type": kind, "repo": "a", "key": key, **fields}


def spent(minute, key, step):
    return line(minute, "spent", key, step=step, turns=2, tokens_in=100, tokens_out=10, minutes=1.0, usd=0.5)


def sent(minute, key, sender, verdict, by, step="build", **more):
    return line(minute, "sent_to", key, step=step, by=by, sender=sender, verdict=verdict, **more)


# A saved copy of old events: a pair, a pair with lines between, a lone `rejected`, then a `sent_to` from a check, a retry, your-review and proof.
OLD = [
    spent(0, "1", "tasks"),
    line(1, "rejected", "1", note="Wrong way", by="person"),
    sent(1, "1", "approve", "REJECTED", "board", step="tasks", who=""),
    spent(2, "1", "tasks"),
    line(3, "finished", "1"),
    spent(4, "2", "tasks"),
    line(5, "rejected", "2", note="", by="principal"),
    line(5, "resumed", "2"),
    line(5, "intervened", "3", what="reject", step="approve"),
    sent(6, "2", "approve", "REJECTED", "session", step="tasks"),
    spent(7, "2", "tasks"),
    line(8, "finished", "2"),
    spent(9, "3", "tasks"),
    line(10, "rejected", "3", note="Not this one"),
    line(10, "held", "3", held_as="stop", reason="Rejected at approve: Not this one", reason_code="rejected"),
    spent(11, "4", "build"),
    sent(12, "4", "ai-review", "CHANGES_NEEDED", "check", who=""),
    spent(13, "4", "build"),
    line(14, "finished", "4"),
    spent(15, "5", "build"),
    line(16, "intervened", "5", what="retry", step="ci"),
    line(16, "retried", "5", note="Again", by="person"),
    sent(16, "5", "ci", "REJECTED", "board", who="person"),
    spent(17, "5", "build"),
    line(18, "finished", "5"),
    spent(19, "6", "build"),
    line(20, "intervened", "6", what="your-review", step=""),
    line(20, "rework", "6"),
    sent(20, "6", "your-review", "REJECTED", "terminal", who="person"),
    spent(21, "6", "build"),
    line(22, "finished", "6"),
    spent(23, "7", "build"),
    line(24, "proof", "7", bug=False, unverified=0, skipped=False, base="", head="", hidden_failed=1),
    sent(25, "7", "proof", "FAILED", "check", who=""),
    spent(26, "7", "build"),
    line(27, "finished", "7"),
]
# `workshop stats` on that copy, from the code before a no was one line.
TEXT = """Work items finished: 6
First pass: 0 of 6
First pass by the machine: 4 of 6
Average cost per work item (API-equivalent USD): $1.00 (delivery $1.00, prepare $0.00)
Rounds per work item: 2.00
Sent back, by sender:
  you: 4 (0.57 per work item)
  ai-review: 1 (0.14 per work item)
  proof: 1 (0.14 per work item)
Sent back, by cause:
  ai-review: unset 1
  your-review: unset 1
Interventions per work item: 0.50 (3 in all)
Where you stepped in:
  1 x reject at approve
  1 x retry at ci
  1 x your-review
By step:
  build: 8 rounds, 800 tokens in, 80 out, 8.0 min, $4.00
  tasks: 5 rounds, 500 tokens in, 50 out, 5.0 min, $2.50"""
DATA = {"work_items_finished": 6, "first_pass": 0, "first_pass_machine": 4, "rounds_per_work_item": 2.0, "senders": {"you": 4, "ai-review": 1, "proof": 1}, "send_back_causes": {"ai-review": {"unset": 1}, "your-review": {"unset": 1}}, "stops": {"rejected": 1}}


def read(events):
    """The lines as workshop reads them from the log, once the move is done."""
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / "events.jsonl"
        path.write_text("".join(json.dumps(event) + "\n" for event in moved_log(events)), encoding="utf-8")
        return read_jsonl(path)


def figures(events):
    built = share.build(events, "2026-01-01", "2026-12-26", "0", "0")
    return stats(events), json.dumps(stats_data(events)), json.dumps(built), week_figures.rows(events, stamp(AT) + 86400, stats_module.WORK)


def old_came_back(event):
    return event | {"by": event["sender"]} if event["type"] == "sent_to" and event["verdict"] != "PASSED" else None


def old_senders(events):
    senders = Counter(e["by"] for e in stats_module._machine_send_backs(events))
    senders["you"] += sum(e["type"] in ("rejected", "rework") for e in events)
    return dict((+senders).most_common())


def old_figures(events):
    with mock.patch.object(stats_module, "came_back", old_came_back), mock.patch.object(share, "came_back", old_came_back), mock.patch.object(ladder, "came_back", old_came_back), mock.patch.object(stats_module, "_senders", old_senders), mock.patch.object(share, "_senders", old_senders):
        return figures(events)


def acts(rng):
    """One made-up log, with each no in the old form and in the new one."""
    old, new = [], []
    for minute in range(rng.randrange(1, 40)):
        key, kind = rng.choice("123"), rng.choice(("pair", "lone", "check", "retry", "rework", "spent", "finished"))
        by, words = rng.choice(("person", "principal")), rng.choice(("", "No"))
        if kind in ("pair", "lone"):
            old.append(line(minute, "rejected", key, note=words, by=by))
            to = ""
            if kind == "pair":
                to = rng.choice(("tasks", "build"))
                old.append(sent(minute, key, "approve", "REJECTED", "board", step=to, who=by))
            new.append(sent(minute, key, "approve", "REJECTED", "board", step=to, who=by, note=words))
            continue
        same = {
            "check": sent(minute, key, rng.choice(("ai-review", "qa", "proof")), "FAILED", "check", who=""),
            "retry": sent(minute, key, "ci", "REJECTED", "board", who=by),
            "rework": line(minute, "rework", key),
            "spent": spent(minute, key, rng.choice(("build", "ai-review"))),
            "finished": line(minute, "finished", key),
        }[kind]
        old.append(same)
        new.append(same)
    return old, new


class Figures(unittest.TestCase):
    maxDiff = None

    def test_a_saved_copy_of_old_events_gives_the_figures_it_did(self):
        events = read(OLD)
        self.assertEqual(stats(events).split("\nBy model:")[0], TEXT)
        data = stats_data(events)
        self.assertEqual({name: data[name] for name in DATA}, DATA)
        self.assertEqual(figures(events), old_figures(OLD))

    def test_old_and_new_code_and_old_and_new_lines_agree(self):
        rng = random.Random(1306)
        for _ in range(200):
            old, new = acts(rng)
            was = old_figures(old)
            self.assertEqual(figures(read(old)), was)
            self.assertEqual(figures(read(new)), was)


class OneLine(Case):
    def test_each_no_at_a_gate_is_one_sent_to_and_no_rejected(self):
        rng = random.Random(1306)
        for _ in range(60):
            self.setUp()
            run = self.engine.start("repo", "DE-1", self.root, "main", load("gated"), self.source)
            run = self.finish_agent(run, run.step_agent or run.agent, "tasks", "VERDICT: READY\n")
            route = rng.choice((None, {"stop": "Stop."}, {"goto": "tasks", "max": 2}, {"goto": "tasks", "max": 0}, {"goto": "build", "max": 1}))
            run.current["then"] = {"REJECTED": route} if route else {}
            words, to = rng.choice(("", "No", "Use v2\nand more")), rng.choice(("", "", "tasks"))
            self.engine.principal = rng.random() < 0.5
            with self.subTest(route=route, words=words, to=to):
                self.engine.reject(run, words, to=to)
                seen = [e for e in self.engine.store.history() if e["type"] in ("intervened", "sent_to", "rejected") or e.get("held_as") == "stop"]
                self.assertEqual([e["type"] for e in seen if e["type"] != "held"], ["intervened", "sent_to"])
                self.assertEqual([e["type"] for e in seen][:2], ["intervened", "sent_to"])
                self.assertIn("note", seen[1])


class Readers(unittest.TestCase):
    OLD_NO = {"at": AT, "type": "rejected", "repo": "a", "key": "1", "note": "Why"}

    def test_an_old_no_is_no_send_back_of_a_check(self):
        [no] = read([self.OLD_NO])
        self.assertIsNone(came_back(no))
        self.assertEqual(stats_data([no])["senders"], {"you": 1})
        self.assertIsNone(came_back(sent(0, "1", "approve", "REJECTED", "board", step="", note="No")))

    def test_learn_has_one_round_for_each_no_and_none_for_a_retry(self):
        new = sent(3, "1", "approve", "REJECTED", "board", step="", who="principal", note="Third")
        events = read([OLD[1], OLD[2], self.OLD_NO, line(2, "resumed", "1"), new, sent(4, "1", "ci", "REJECTED", "board", who="person")])
        with tempfile.TemporaryDirectory() as folder:
            found = learn._rounds(Path(folder), Path(folder) / "records", SimpleNamespace(replying=False, reviewing=False), events)
            self.assertEqual([(one.name, one.text) for one in found], [("you rejected it", "Wrong way"), ("it was rejected", "Why"), ("the Principal, an agent, rejected it", "Third")])

    def test_an_unasked_build_stops_after_each_form_of_a_no(self):
        with tempfile.TemporaryDirectory() as folder:
            report = Path(folder) / "reply.md"
            report.write_text(REPORT.format(**PLAN), encoding="utf-8")
            run = SimpleNamespace(current={"report": "reply"}, pipeline={"steps": [{"id": "reply"}]}, index_of=lambda name: 0)
            for events, why in (
                ([self.OLD_NO], "a plan of this run was sent back"),
                ([OLD[1], OLD[2]], "you sent a plan of this run back"),
                ([sent(0, "1", "approve", "REJECTED", "board", step="", who="person", note="")], "you sent a plan of this run back"),
                ([sent(0, "1", "approve", "REJECTED", "board", step="tasks", who="principal", note="No")], "the Principal, an agent, sent a plan of this run back"),
                ([sent(0, "1", "qa", "FAILED", "check", step="build", who="")], ""),
            ):
                with self.subTest(events=events):
                    store = SimpleNamespace(events=lambda run, events=events: read(events))
                    self.assertEqual(own_rework._plan_stops(SimpleNamespace(_report=lambda run, step: report, store=store), run), why)


if __name__ == "__main__":
    unittest.main()
