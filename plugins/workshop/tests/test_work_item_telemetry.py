import isolation  # noqa: F401
import ast
import contextlib
import hashlib
import json
import os
import random
import re
import sys
import time
import unittest
from datetime import UTC, datetime, timedelta
from pathlib import Path
from statistics import median
from unittest import mock

PLUGIN = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PLUGIN))

from workshop import events as event_table  # noqa: E402
from workshop.boardview import WORK  # noqa: E402
from workshop.events import logged_as  # noqa: E402
from workshop.features import otel  # noqa: E402
from workshop.share import build  # noqa: E402
from workshop.stats import _waits, stats, stats_data  # noqa: E402

# What the code at b3fd6848 gave for the generated logs, with `sent_back` and `came_back_again` in its JSON as `senders` and `came_back_again`. Its text has "Chat cost" for "Lead cost". A change to a figure moves it.
BEFORE = "9a270dcb462d6936aba785fb4032b4bc645030079d7a44b6586cb19028a84e09"
SEEDS = range(200)


def log(seed):
    """A log of a few work items, with the events each figure reads."""
    rng = random.Random(seed)
    now = datetime(2026, 11, 2, 9, tzinfo=UTC)
    events = []

    def add(logged, repo, key, **fields):
        nonlocal now
        now += timedelta(minutes=rng.randint(5, 900))
        events.append({"at": now.strftime("%Y-%m-%dT%H:%M:%SZ"), **logged_as(logged), "repo": repo, "key": key, **fields})

    def spent(repo, key, step, **fields):
        usd = None if rng.random() < 0.1 else round(rng.uniform(0.05, 9), 2)
        add("spent", repo, key, **{"step": step, "turns": rng.randint(1, 40), "model": rng.choice(["claude-sonnet-5-5", "claude-opus-5-6", "mine"]), "tokens_in": rng.randint(1, 9000), "tokens_out": rng.randint(1, 900), "minutes": rng.randint(1, 60) / 2, "usd": usd, **fields})

    for number in range(rng.randint(3, 8)):
        repo, key = rng.choice(["alpha", "beta"]), str(number)
        add("sized", repo, f"prep-{key}", size=rng.choice("SML"), by="you")
        spent(repo, f"prep-{key}", rng.choice(["interview-work-item-design", "draft", "outline"]))
        add("signed_off", repo, f"prep-{key}")
        add("claimed", repo, key)
        add("rated", repo, key, risk=rng.choice(["low", "medium", "high"]), by=rng.choice(["you", "default"]))
        add("profiled", repo, key, cell=rng.choice(["S-low", "M-medium", ""]))
        for step in ("tasks", "build", "ai-review"):
            spent(repo, key, step)
            if rng.random() < 0.3:
                add("sent_to", repo, key, step="build", sender=rng.choice(["qa", "ci", "ai-review", "copilot"]), verdict=rng.choice(["FAILED", "CHANGES_NEEDED", "REJECTED"]))
                spent(repo, key, "build")
        if rng.random() < 0.3:
            add("sent_to", repo, key, step=rng.choice(["build", ""]), sender="approve", verdict="REJECTED", note="No")
        if rng.random() < 0.3:
            add("rework", repo, key)
        if rng.random() < 0.5:
            add("stop", repo, key, reason="CI needs a look")
            add("intervened", repo, key, what=rng.choice(["approve", "answer", "your-review"]), step=rng.choice(["tasks-ok", ""]))
        add("shadow", repo, key, step=rng.choice(["handover", "tasks-ok"]), verdict=rng.choice(["passes", "asks"]), source="work_item", head="abc", score=1, reviewer={"risk": rng.choice(["low", "medium", "high"])})
        add("finding", repo, key, step="ai-review", id=f"f{number}", outcome=rng.choice(["fixed", "disputed", "dropped"]), round=1, model="claude-opus-5-6", kind=rng.choice(["blocking", "note"]))
        add("step", repo, key, step="build", state="done", pr=f"https://x/pull/{number}", peak_context=rng.randint(100, 9000))
        if rng.random() < 0.2:
            add("split", repo, key, parts=[str(rng.randint(0, 8))])
        if rng.random() < 0.8:
            add("finished", repo, key, pr=f"https://x/pull/{number}", **({"outcome": "analysed"} if rng.random() < 0.15 else {}))
        if rng.random() < 0.7:
            add("merged", repo, key, head=rng.choice(["abc", "def"]), changed=rng.randint(0, 20))
            spent(repo, f"ci-{number}", "build")
            add("finished", repo, f"ci-{number}", pr=f"https://x/pull/{number}")
        if rng.random() < 0.3:
            spent(repo, key, "score", scorer="s", check=True)
            add("scored", repo, key, scorer="s", passed=True, score=rng.randint(1, 5), week="2026-W45", step_model="claude-opus-5-6")
        if rng.random() < 0.5:
            spent("workshop", "lead", "principal")
        if rng.random() < 0.3:
            add("correction", repo, key, correction=f"c{number}", state=rng.choice(["proposed", "approved", "rejected"]), work_item="9")
    spent("chat", "size", "size", check=True)
    return events


def figures(events):
    """The text, `--json` and `--share`. Only `schema` differs, so it's left out."""
    shared = build(events, "", "2026-12-26", None, None)
    del shared["schema"]
    return [stats(events), stats_data(events), shared]


def keys(found):
    if isinstance(found, dict):
        return set(found).union(*map(keys, found.values()))
    return set().union(*map(keys, found)) if isinstance(found, list) else set()


@contextlib.contextmanager
def utc():
    """The text counts working hours in local time, which would move the figures with the machine."""
    try:
        with mock.patch.dict(os.environ, {"TZ": "UTC"}):
            time.tzset()
            yield
    finally:
        time.tzset()


class OldAndNewFigures(unittest.TestCase):
    def put_the_older_median_back(self, events, found):
        """The code at BEFORE counted a wait with no working time as zero in the median wait on you. Every other figure stays as found."""
        waits, said = _waits(events, WORK), found[1]["interventions"]
        left_out = waits.count(0)
        self.assertEqual(said.pop("waits_left_out"), left_out)
        if waits:
            said["median_wait_minutes"] = median(waits) / 60
            older = f"Median wait on you: {median(waits) / 60:.0f} min of working time, over {len(waits)} stops, {left_out} of them wholly out of hours"
            found[0], lines = re.subn(r"^Median wait on you: .*$", older, found[0], flags=re.MULTILINE)
            self.assertEqual(lines, 1)
        return left_out

    def test_the_logs_give_the_figures_they_gave(self):
        digest, left_out = hashlib.sha256(), 0
        with utc():
            for seed in SEEDS:
                events = log(seed)
                found = figures(events)
                left_out += self.put_the_older_median_back(events, found)
                self.assertIsNone(found[1].pop("run_end_to_merge"))  # newer than BEFORE, and no log here has a merge by the tick
                self.assertEqual(found[1].pop("other_comments"), {"summed": 0, "taken": 0, "usd": 0})  # newer too, and no log here has such a comment
                self.assertEqual(found[1].pop("file_waits"), {"waits": 0, "hours": 0, "by_hand": 0, "open": 0})  # newer too, and no log here has a file hold
                self.assertEqual(found[1].pop("merge_minutes"), {})  # newer too, and no log here has a run that ended with its PR in line
                digest.update(json.dumps(found, sort_keys=True).encode())
        self.assertGreater(left_out, 0)
        self.assertEqual(digest.hexdigest(), BEFORE)

    def test_no_name_in_the_json_holds_ticket(self):
        with utc():
            for seed in SEEDS:
                events = log(seed)
                found = keys(stats_data(events)) | keys(build(events, "", "2026-12-26", None, None))
                self.assertEqual({name for name in found if "ticket" in name}, set())

    def test_the_generated_logs_reach_the_renamed_figures(self):
        with utc():
            found = [stats_data(log(seed)) for seed in SEEDS]
        for name in ("work_items_finished", "cost_per_work_item", "rounds_per_work_item", "by_work_item", "send_backs_per_merged", "lead_cost_per_merged"):
            self.assertTrue(any(data[name] for data in found), name)
        self.assertTrue(any(data["interventions"]["per_work_item"] for data in found))


class Labels(unittest.TestCase):
    def test_only_the_key_of_the_run_goes_out_as_work_item(self):
        table, rng = event_table.table(), random.Random(0)
        for kind, event in table.items():
            fields = event_table.COMMON | event.required | event.optional | event.retired
            for name, found in fields.items():
                if name != "key" and found.mark:
                    self.assertNotEqual(found.sent_as or name, "work_item", f"{kind}.{name}")
            for n in range(20):
                line = {name: f"other-{name}" for name in fields if rng.random() < 0.7}
                line |= {"at": "2026-12-26T10:00:00Z", "type": kind, "key": f"run-{n}"}
                sent = {one["key"]: one["value"] for one in otel.record(line, table, 0)["attributes"]}
                self.assertEqual(sent["work_item"], {"stringValue": f"run-{n}"}, kind)
                self.assertFalse({"ticket", "other_ticket"} & sent.keys(), kind)

    def test_no_tag_on_spend_is_named_ticket(self):
        for path in sorted((PLUGIN / "workshop").rglob("*.py")):
            for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
                if isinstance(node, ast.Dict):
                    names = {key.value for key in node.keys if isinstance(key, ast.Constant)}
                    if {"repo", "step"} <= names:
                        self.assertNotIn("ticket", names, f"{path.name}:{node.lineno}")


if __name__ == "__main__":
    unittest.main()
