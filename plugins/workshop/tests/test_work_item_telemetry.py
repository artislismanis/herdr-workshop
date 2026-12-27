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
from unittest import mock

PLUGIN = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PLUGIN))

from workshop import events as event_table  # noqa: E402
from workshop.events import logged_as  # noqa: E402
from workshop.features import otel  # noqa: E402
from workshop.saved_names import EVENTS, reader  # noqa: E402
from workshop.share import build  # noqa: E402
from workshop.stats import stats, stats_data  # noqa: E402

# What the code at 550b3be4 gave for the generated logs, so a change to a figure moves it.
BEFORE = "ba87232c1037df322a0ac961944ba8775804bac8c68380ae8bb213ffee285930"
RENAMED = {"work_items_finished": "tickets_finished", "cost_per_work_item": "cost_per_ticket", "rounds_per_work_item": "rounds_per_ticket", "by_work_item": "by_ticket", "per_work_item": "per_ticket", "work_items": "tickets"}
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
        spent(repo, f"prep-{key}", rng.choice(["design", "draft", "outline"]))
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
        add("shadow", repo, key, step=rng.choice(["handover", "tasks-ok"]), verdict=rng.choice(["passes", "asks"]), source="ticket", head="abc", score=1, reviewer={"risk": rng.choice(["low", "medium", "high"])})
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


def old_names(found):
    if isinstance(found, dict):
        return {RENAMED.get(name, "ticket" if name == "work_item" else name): old_names(value) for name, value in found.items()}
    if isinstance(found, list):
        return [old_names(value) for value in found]
    if isinstance(found, float):
        return round(found, 6)
    return "ticket" if found == "work_item" else found


def figures(events):
    """The text, `--json` and `--share`, under the old names. Only `schema` differs, so it's left out."""
    events = [reader(EVENTS)(event) for event in events]
    shared = build(events, "", "2026-12-26", None, None)
    del shared["schema"]
    text = re.sub(r"(  \w+: \d+) merged(, \d+ rejected)", r"\1 landed\2", stats(events)).replace(", not ended", ", not landed")
    data = stats_data(events)
    for one in data["corrections"].values():
        one["landed"] = one.pop("merged")
        one["open"] = {key: what.replace(", not ended", ", not landed") for key, what in one["open"].items()}
    return [text.replace("  work_item: ", "  ticket: ").replace("(work_item)", "(ticket)"), old_names(data), old_names(shared)]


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
    def test_old_logs_give_the_same_figures_under_the_new_names(self):
        digest = hashlib.sha256()
        with utc():
            for seed in SEEDS:
                digest.update(json.dumps(figures(log(seed)), sort_keys=True).encode())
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
