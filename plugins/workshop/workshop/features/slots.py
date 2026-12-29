"""Free slots: how long a slot stood free, and whether a ready work item waited meanwhile."""

import functools
import time
from collections import Counter, defaultdict
from datetime import UTC, datetime, timedelta
from typing import Any

from ..blocking import BLOCKED, queue_of
from ..engine import Engine
from ..events import NAME, NUMBER, Event, Field
from ..launch import being_prepared, load_held, slots_used, your_pile
from ..store import SNAPSHOT, stamp

STATE = "slots.json"  # what the last tick saw, and when
GAP = 30 * 60  # seconds with no tick after which nobody knows if a slot was free
DAYS = 14  # the days the text lists, as `--json` has them all


def linked(snapshot: dict[str, Any]) -> dict[str, Any]:
    """The saved backlog with the Jira blockers among its links. Only `look` uses it, so the order of the queue stays the same."""
    repos = snapshot.get("repos", {})
    return snapshot | {"repos": {name: held | {"links": held.get("links", {}) | {item["key"]: [{"key": key} for key in item["blockers"]] for item in held.get("items", []) if "blockers" in item}} for name, held in repos.items()}}


def look(engine: Engine, cfg: dict[str, Any]) -> tuple[str, str]:
    """The slots as a tick leaves them. A limit is named without its figures, or each tick would log a new reason."""
    active = slots_used(engine)
    if active >= cfg.get("max_active", 2):
        return "full", ""
    limits = {"usage limits": engine.throttle.hold_new(active), "max_waiting": your_pile(engine, cfg), "max_load": load_held(cfg)}
    snapshot = engine.store.read(SNAPSHOT)
    queue = functools.cache(lambda: queue_of(engine, cfg, linked(snapshot)))
    if holding := [name for name, held in limits.items() if held]:
        repos = snapshot.get("repos", {})
        queued = ((name, item["key"]) for name in cfg["repos"] for item in repos.get(name, {}).get("items", []) if item["column"] == "queued")
        waiting = [f"{name}/{key}" for name, key in queued if not engine.store.exists(name, key) and not being_prepared(engine, name, key)]
        if not waiting:
            return "empty", ""
        if holding == ["max_waiting"] and all(map(queue().wait, waiting)):
            return "blocked", ""
        return "held", holding[0]
    skipped = engine.store.read("skipped.json")

    def blocked(work_item: str, reason: str) -> bool:
        # A `max_open_prs` reason can hide a blocker, so check the links: features/slots.md
        return bool(BLOCKED.fullmatch(reason) or reason.endswith("at max_open_prs") and queue().wait(work_item))

    ready = next((f"{work_item}: {reason}" for work_item, reason in skipped.items() if not blocked(work_item, reason)), "")
    return ("held", ready) if ready else ("blocked" if skipped else "empty", "")


def tick_ended(engine: Engine, cfg: dict[str, Any]) -> None:
    """Logs only a change, or a tick after a gap, as a line a tick would soon be most of the log."""
    (state, reason), before, now = look(engine, cfg), engine.store.read(STATE), time.time()
    gap = now - before["at"] if before else 0
    gap = round(gap) if gap > GAP else 0
    if gap or (state, reason) != (before.get("state"), before.get("reason")):
        engine.store.note("workshop", "slots", "slots", state=state, reason=reason, gap=gap)
    engine.store.write(STATE, {"at": now, "state": state, "reason": reason})


def figures(events: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    """Free minutes for each UTC day, as `empty`, `blocked` and `held` by reason."""
    looks = [e for e in events if e["type"] == "slots"]
    if not looks:
        return {}
    found: dict[str, Counter[str]] = defaultdict(Counter)
    ends = [stamp(e["at"]) - e["gap"] for e in looks[1:]] + [stamp(events[-1]["at"])]
    for e, end in zip(looks, ends):
        at = datetime.fromtimestamp(stamp(e["at"]), UTC)
        # Don't trust `state` alone, as a `held` reason can name a blocker: features/slots.md
        why = "blocked" if e["state"] == "blocked" or BLOCKED.fullmatch(e["reason"].partition(": ")[2]) else e["reason"]
        while e["state"] != "full" and at.timestamp() < end:
            midnight = at.replace(hour=0, minute=0, second=0) + timedelta(days=1)
            until = min(midnight, datetime.fromtimestamp(end, UTC))
            found[f"{at:%Y-%m-%d}"][why] += (until - at).total_seconds() / 60
            at = until
    return {day: {"empty": round(spent.pop("", 0), 1), "blocked": round(spent.pop("blocked", 0), 1), "held": {why: round(minutes, 1) for why, minutes in spent.most_common()}} for day, spent in found.items()}


def stats_figures(events: list[dict[str, Any]]) -> dict[str, Any]:
    return {"free_slots": figures(events)}


def stats_lines(events: list[dict[str, Any]]) -> list[str]:
    found = []
    for day, spent in list(figures(events).items())[-DAYS:]:
        found.append(f"  {day}: {spent['empty']:.0f} with the queue empty, {spent['blocked']:.0f} with each work item blocked, {sum(spent['held'].values()):.0f} while a ready work item waited")
        found += [f"    {minutes:.0f} {why}" for why, minutes in list(spent["held"].items())[:3]]
    return ["Minutes a slot stood free:", *found] if found else []


EVENTS = {
    "slots": Event(
        "2026-12-22",
        "A tick ended with the slots in another state than the last tick left them in, or ran after a gap.",
        {
            "state": Field("`full`, `held`, `blocked` or `empty`. The last three mean a slot is free. On `held` a ready work item waits. On `blocked` all waiting work items are blocked. On `empty` nothing is queued", mark=NAME),
            "reason": Field("on `held`, the limit that holds every work item, or the first work item held and why. Empty otherwise"),
            "gap": Field("the seconds since the last tick where that is over 30 minutes, else 0. No state is known for them", mark=NUMBER),
        },
    )
}
