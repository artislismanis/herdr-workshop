"""`workshop status` and `workshop stats` say the same after the move to format 3 as the older version said before it: docs/reference/run-files.md, Names, paths and events in a move.

`moved_figures.json` holds what the older version said. To record it again, copy this file into the tests of a checkout of bd55f932 and run `python3 test_moved_figures.py record` there.
"""

import isolation  # noqa: F401
import contextlib
import io
import json
import os
import random
import re
import sys
import time
import unittest
from pathlib import Path
from unittest import mock

import test_move_state as base
from workshop.__main__ import main
from workshop.features import status
from workshop.stats import stats_data

FIGURES = Path(__file__).with_name("moved_figures.json")
SEED, CASES = 1315, 5  # so many states in each format
COMMANDS = ("status", "status --json", "stats", "stats --json")
TALKS = ("requirements", "design", "grill-plan", "draft-plan")
# The words of each format, the older one first.
WORDS = {
    1: {"build": "implement", "yours": "self-review", "second": "independent-review", "review": "independent_review", "chat": "lead-chat", "lead": "workstream-lead", "operator": "lead"},
    2: {"build": "build", "yours": "your-review", "second": "second-ai-review", "review": "second_ai_review", "chat": "principal", "lead": "lead", "operator": "operator"},
}
AFTER_A_STOP = (("lead_answered", {"rule": "x"}), ("lead_left", {"suggest": "x"}), ("lead_retried", {"why": "x"}), ("lead_acted", {"act": "resume"}), ("unparked", {"reason": "x"}), ("landed", {"state": "closed"}), ("intervened", {"what": "answer"}), ("intervened", {"what": "approve"}))
# Each name in the output of the older version that has a new one.
RENAMED = {
    "requirements": "interview-work-item-requirements", "design": "interview-work-item-design", "grill-plan": "interview-work-item", "draft-plan": "write-work-item",
    "sent_back": "senders", "sent_back_again": "came_back_again", "Lead cost per merged work item": "Chat cost per merged work item",
}
IN_WORDS = re.compile(rf"(?<![\w-])({'|'.join(sorted(RENAMED, key=len, reverse=True))})(?![\w-]| note)")
# A record from bd55f932 can't give these: docs/reference/run-files.md, Names, paths and events in a move.
MEDIANS = {"format 1, state 0": 14.0, "format 1, state 3": 92.0, "format 1, state 4": 58.0, "format 2, state 2": 246.0, "format 2, state 3": 304.0}


class Made:
    """One state in an old format. It uses `random()` alone, as that gives the same numbers in each version of Python."""

    def __init__(self, seed, number):
        self.rng, self.number, self.words, self.log, self.runs = random.Random(seed), number, WORDS[number], [], {}
        for key in ("K-1", "K-2", "K-3", "prep-K-4"):
            self.key, self.repo = key, self.pick("shop", "site")
            self.one_run()

    def pick(self, *some):
        return some[int(self.rng.random() * len(some))]

    def upto(self, most):
        return int(self.rng.random() * (most + 1))

    def add(self, name, /, **more):
        at = len(self.log)
        self.log.append({"at": f"2026-{3 + at // 280:02}-{1 + at // 10 % 28:02}T{8 + at % 10:02}:{self.upto(59):02}:00Z", "type": name, "repo": self.repo, "key": self.key} | more)

    def stop(self, reason, code):
        kind = self.pick("stop", "wait")
        if self.number == 1:
            self.add({"stop": "parked", "wait": "waiting"}[kind], reason=reason, reason_code=code)
        else:
            self.add("held", reason=reason, reason_code=code, held_as=kind)

    def send_back(self, to, sender, verdict="CHANGES_NEEDED"):
        if self.number == 1:
            self.add("sent_back", step=to, by=sender, verdict=verdict)
        else:
            self.add("sent_to", step=to, by="check", sender=sender, verdict=verdict)

    def said_no(self, gate, to):
        """Both lines that one no left in an older log. One with no step after it left the first alone."""
        if self.number == 1:
            return self.send_back(to, gate, "REJECTED")
        self.add("rejected", note="Not yet.", by=self.pick("person", "principal"))
        if self.pick(True, False):
            self.add("sent_to", step=to, by="board", sender=gate, verdict="REJECTED", who="")

    def round_of(self, step):
        self.add("step", step=step, state="running")
        self.add("spent", step=step, turns=1 + self.upto(9), model=self.pick("opus", "sonnet"), tokens_in=self.upto(9000), tokens_out=self.upto(900), minutes=float(self.upto(40)), usd=self.upto(400) / 100, asked=self.pick(True, False))
        if self.pick(True, False):
            self.add("denied", step=step, tool="Bash", kind=self.pick("hook", "rule"))
            self.add("tested", step=step, minutes=float(self.upto(9)), calls=1 + self.upto(4))
            self.add("soft_limit", step=step, minutes=30)
        self.add("step", step=step, state="done", verdict="PASS")

    def one_run(self):
        words, steps = self.words, [self.pick(*TALKS), self.words["build"], "ai-review", "security", self.words["yours"]]
        self.add("claimed", override=False, restart=False)
        self.add("rated", risk=self.pick("low", "medium", "high"), by=self.pick("person", "default"), suggested="low")
        for step in steps:
            self.round_of(step)
            if step in TALKS:  # its one verdict is READY, so it sends nothing back and hits no cap
                continue
            for _ in range(self.upto(2)):
                to = self.pick(*steps[:2], steps[1])
                self.send_back(to, step)
                self.round_of(to)
            if self.pick(True, False):
                self.stop(f"{step} still says FAILED after 2 rounds.", self.pick("rounds", "question"))
                name, more = self.pick(*AFTER_A_STOP)
                self.add(name, step=step, **more)
        self.said_no(steps[0], steps[1])
        self.add("finding", step="ai-review", id="F1", kind="blocking", outcome=self.pick("fixed", "disputed"), round=1, model="opus", cause=self.pick("ticket", "plan", "build"))
        self.add("send_back_cause", source="ai-review", causes=[self.pick("ticket", "plan")])
        self.add("scored", scorer="s", target=words["build"], label="ok", score=1.0, passed=True, step_model="opus", week="2026-W10")
        self.add("shadow", step="handover", verdict=self.pick("passes", "asks"), why=[], source=self.pick("ticket", "sweep"), reviewer={"risk": self.pick("low", "high")})
        self.add("intervened", what=words["yours"], step=words["yours"])
        self.add(words["review"], delivery=self.key, pr="https://github.com/o/r/pull/1")
        self.round_of(words["second"])
        self.add("independent_verdict", verdict="PASS", blocking=[], head="abc")
        for role in ("chat", "lead", "operator"):
            self.add("spent", step=words[role], turns=1, model="opus", tokens_in=5, tokens_out=5, minutes=1.0, usd=self.upto(90) / 100, repo="workshop", key="lead")
        self.add("landed_by_tick", pr="https://github.com/o/r/pull/1")
        self.save(steps, self.ending())

    def ending(self):
        """How the run stands, in the fields of its format."""
        now = self.pick("works", "stop", "wait", "merged")
        if now == "merged":
            pr = f"https://github.com/o/{self.repo}/pull/{1 + self.upto(8)}"
            self.add("finished", pr=pr, pipeline=self.pick("ticket", "ticket-solo"))
            self.add("merged", by="person", approved=self.pick(True, False), changed=self.upto(3), pr=pr)
            self.add("landed", state="merged", pr=pr, pipeline="ticket")
            return {"pr": pr, "landed": self.pick("merged", "closed")} | ({"status": "done"} if self.number == 1 else {"state": "finished"})
        reason = {"reason": "Which one?", "reason_code": self.pick("question", "broken")} if now != "works" else {}
        if self.number == 1:
            return reason | {"status": {"works": "running", "stop": "parked", "wait": "waiting"}[now]}
        return reason | ({"state": "working"} if now == "works" else {"state": "held", "held_as": now})

    def save(self, steps, more):
        pipeline = {"name": self.pick("ticket", "ticket-solo"), "steps": [{"id": step, "kind": "agent", "prompt": "mine.md"} for step in steps]}
        self.runs[f"runs/{self.repo}--{self.key}.json"] = {
            "format": self.number, "repo": self.repo, "key": self.key, "repo_path": "/src/shop", "base": "main", "pipeline": pipeline, "step": self.upto(4), "sent_back": self.pick("", steps[1]),
        } | ({"self_reviewed": "abc"} if self.number == 2 else {}) | more


def said_of(state):
    """What each command prints for the saved files of this test case."""
    config = state.temp / "config.toml"
    config.write_text("[repos]\n", encoding="utf-8")
    found = {}
    with mock.patch.dict(os.environ, {"WORKSHOP_CONFIG": str(config)}), mock.patch.object(status, "ago", lambda _: "a while"):
        for command in COMMANDS:
            out, err = io.StringIO(), io.StringIO()
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                code = main(command.split())
            state.assertEqual((code, err.getvalue()), (0, ""), command)
            found[command] = json.loads(out.getvalue()) if command.endswith("--json") else out.getvalue().splitlines()
    return found


def with_new_names(found):
    """What the older version said, with each new name in place of its old one."""
    return json.loads(IN_WORDS.sub(lambda word: RENAMED[word[1]], json.dumps(found)))


def in_order(found):
    """The same, in one order, as rows are sorted by names that the move changes."""
    if isinstance(found, dict):
        return {key: in_order(value) for key, value in sorted(found.items())}
    return sorted(map(in_order, found), key=lambda one: json.dumps(one)) if isinstance(found, list) else found


class Figures(base.State):
    maxDiff = None

    def setUp(self):
        super().setUp()
        self.addCleanup(time.tzset)  # after the patch below ends
        zone = mock.patch.dict(os.environ, {"TZ": "UTC"})  # a wait counts working hours by the clock of the machine
        zone.start()
        self.addCleanup(zone.stop)
        time.tzset()

    def cases(self):
        for number in (1, 2):
            for at in range(CASES):
                self.fresh()
                yield f"format {number}, state {at}", number, Made(SEED + at, number)

    def test_each_row_and_figure_is_the_one_the_older_version_gave(self):
        recorded, kinds, fewer = json.loads(FIGURES.read_text(encoding="utf-8")), set(), 0
        for name, _, made in self.cases():
            kinds |= {one["type"] for one in made.log}
            with self.subTest(name):
                for file, run in made.runs.items():
                    self.write(file, run)
                self.write("events.jsonl", made.log)
                self.apply()
                then, now = with_new_names(recorded[name]), said_of(self)
                fewer += self.expect_design_note(then)
                self.expect_waits_left_out(name, then)
                now["stats --json"] = {key: now["stats --json"].get(key) for key in then["stats --json"]}  # a later version can have more
                now["stats --json"]["week_figures"].remove({"question": "late", "row": 1, "figure": "Late faults for each merge", "now": None, "before": None, "state": "not judged"})  # the older version had no such row
                for title, key in (("needs you", "needs_you"), ("with the Principal", "with_principal")):  # the older version had no counts
                    now["status"].remove(f"{title}: {now['status --json'].pop(key)}, see workshop needs-you")
                self.assertEqual(in_order(now), in_order(then))
        self.assertLessEqual({"rejected", "sent_to", "unparked", "landed", "landed_by_tick", "lead_answered", "lead_left", "lead_retried", "lead_acted"}, kinds)
        self.assertGreater(fewer, 0)

    def expect_design_note(self, then):
        """A row that differs: the rounds without a design note, and how many of them came back again. A send-back to a talk is no such round. The older version knew the talks by their new names alone, so it counted one to an old name. The record has its row for the same log with the new names, which the move has to give."""
        was, new = then["stats --json"]["design_note"], then.pop("design_note")
        self.assertEqual(was["with_note"], new["with_note"])
        row = "  without a design note: {rounds} rounds, {came_back_again} sent back again"
        then["stats --json"]["design_note"] = new
        then["stats"][then["stats"].index(row.format(**was["without_note"]))] = row.format(**new["without_note"])
        return was["without_note"]["rounds"] - new["without_note"]["rounds"]

    def expect_waits_left_out(self, name, then):
        """The median wait on you differs too, as it skips waits with no working time. The older version counted them as zero. In these states, its line says how many there were."""
        was = then["stats --json"]["interventions"]
        at, line = next((at, line) for at, line in enumerate(then["stats"]) if line.startswith("Median wait on you: "))
        left_out = int(re.search(r"(\d+) of them wholly out of hours", line)[1])
        self.assertEqual(name in MEDIANS, bool(left_out))
        median = MEDIANS.get(name, was["median_wait_minutes"])
        then["stats --json"]["interventions"] = was | {"median_wait_minutes": median, "waits_left_out": left_out}
        then["stats"][at] = f"Median wait on you: {median:.0f} min of working time, over {was['stops_measured'] - left_out} stops, {left_out} more left out with no working time"


def record():
    """Writes what this version says of the states in format 2. It turns those in format 1 into format 2 first, as its own move does."""
    test, found = Figures(), {}
    test.setUp()
    names = base.move_state.Names(test.root, base.move_state.load(base.move_state.TABLES))
    for name, number, made in test.cases():
        for file, run in made.runs.items():
            test.write(file, names.run(run) if number == 1 else run)
        log = [names.event(one) if number == 1 else one for one in made.log]
        test.write("events.jsonl", log)
        found[name] = said_of(test) | {"design_note": stats_data([one | {key: RENAMED.get(one[key], one[key]) for key in ("step", "sender") if key in one} for one in log])["design_note"]}
    test.doCleanups()
    FIGURES.write_text("{\n" + ",\n".join(f"{json.dumps(name)}: {json.dumps(one, separators=(',', ':'))}" for name, one in found.items()) + "\n}\n", encoding="utf-8")


if __name__ == "__main__":
    record() if sys.argv[1:] == ["record"] else unittest.main()
