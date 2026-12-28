"""What this machine spent on each past UTC day, as `spend_day` events: spend_day.md."""

import fcntl
import os
import re
import socket
from collections import defaultdict
from collections.abc import Callable, Iterator
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from .. import cost, transcripts
from ..engine import Engine
from ..events import ID, NAME, NUMBER, Event, Field, came_back
from ..outcomes import DAY
from ..share import NOT_A_WORK_ITEM, PSEUDO
from ..shell import ToolError
from ..store import read_state, stamp
from ..tools import claude_settings
from . import Command
from .otel import host_of

STATE, LOCK = "spend-day.json", "spend-day.lock"  # the state has the days that are done
AFTER = 60 * 60  # seconds past midnight before a day is read, as a late line can still arrive
AGAIN = 60 * 60  # seconds before a tick reads again, after a transcript it couldn't open
KEPT = 30  # the `cleanupPeriodDays` of Claude Code where your settings have none
NONE = "none"  # the work item and its repo, on spend that has no work item
OWN = "own sessions"
MIX = ("group", "family", "rework", "work_repo", "work_item")  # one event for each mix of these in a day
NEITHER = re.compile(rf"{NOT_A_WORK_ITEM.pattern}|rev-\d+")  # keys of runs that are no work item
PART = re.compile(r"-(requirements|design|\d+)$")  # the end of a step id that covers one part of a talk
MOVES = ("step", "claimed", "finished", "dropped", "ended", "swept", "merged", "tidied")  # each ends the step a run was at
GROUPS = {
    "plan": ("tasks", "approve", "interview-work-item", "write-work-item", "outline", "light", "explore", "join", "queue", "size", "risk"),
    "build": ("acceptance-tests", "build", "qa", "open-pr", "pr-text", "ci", "fix-ci", "fix-conflict", "restack", "investigate", "write-up"),
    "review": ("evidence", "proof", "ai-review", "security", "second-ai-review", "second-check", "fresh-read", "panel", "copilot", "reply", "other-comments", "your-review", "report-review", "release", "after-merge", "live-check", "measure"),
    "principal": ("principal", "lead"),
    "other": ("sweep", "decide", "logs", "operator", "reconcile", "follow-ups", "score", "cause", "publish", "chat-find", "chat-react", "chat-outcome", "chat-reply"),
}
GROUP_OF = {step: group for group, steps in GROUPS.items() for step in steps}
EVENTS = {
    "spend_day": Event(
        "2026-12-28",
        "What this machine spent on a past UTC day, for one mix of group, family, rework and work item. Logged under `workshop` and `spend`.",
        {
            "day": Field("the UTC day it is about, such as `2026-12-27`. `at` is when it was logged", mark=NAME),
            "host": Field("the `host` of your telemetry tags, else the name of the machine", mark=NAME),
            "group": Field("`plan`, `build`, `review`, `principal`, `own sessions` or `other`", mark=NAME),
            "family": Field("the family of the model, such as `Opus`, or `Other` for a model with no price", mark=NAME),
            "rework": Field("true where the work had gone back at least once", mark=NUMBER),
            "work_repo": Field("the repo of the work item, or `none`", mark=NAME),
            "work_item": Field("the key of the work item, or `none`", mark=ID, sent_as="other_work_item"),
            "usd": Field("API-equivalent dollars", mark=NUMBER),
        },
    )
}

RunId = tuple[str, str]  # repo and key


def group_of(step: str) -> str:
    return GROUP_OF.get(step) or GROUP_OF.get(PART.sub("", step), "other")


def _family(model: str) -> str:
    model = model.split("[")[0]  # a one-shot call can name its context size, as in `[1m]`
    return model.split("-")[1].title() if model in cost.RATES else "Other"


def _work_item(run: RunId | None) -> RunId:
    if not run:
        return NONE, NONE
    repo, key = run[0], run[1].removeprefix("prep-").removeprefix("check-")
    return (NONE, NONE) if repo in PSEUDO or NEITHER.fullmatch(key) else (repo, key)


def _date(day: int) -> str:
    return datetime.fromtimestamp(day * DAY, UTC).strftime("%Y-%m-%d")


def _number(date: str) -> int:
    return int(stamp(f"{date}T00:00:00Z") // DAY)


class Ties:
    """What the log says of where a message was spent, and the one-shot calls, which leave no transcript."""

    def __init__(self, events: list[dict[str, Any]], root: Path) -> None:
        self.ids: dict[str, tuple[str, bool, RunId]] = {}  # by message id, the step, rework and run that counted it
        self.folders: dict[str, dict[RunId, None]] = {}  # by transcript folder, the runs with that checkout
        self.steps: dict[RunId, list[list[Any]]] = {}  # each [start, end, step, gone back] of a run
        self.rounds: dict[tuple[RunId, str], list[tuple[float, bool | None]]] = {}  # when each round was logged, and whether it was rework, or `None` with no `round` field
        self.calls: list[tuple[float, str, bool, RunId, str, float]] = []
        names = {""} | {found.name for home in ("principal", "lead") if (root / home).is_dir() for found in (root / home).iterdir() if found.is_dir()}
        self.principal = {transcripts.transcripts(root / home / name).name for home in ("principal", "lead") for name in names}  # `lead` is its old name
        back: set[RunId] = set()
        for e in events:
            run, kind = (e["repo"], e["key"]), e["type"]
            if kind in ("worktree", "worktree_gone", "tidied") and e.get("path"):
                self.folders.setdefault(transcripts.transcripts(Path(e["path"])).name, {})[run] = None
            if kind == "claimed":
                back.discard(run)
            elif came_back(e):
                back.add(run)
            if kind in MOVES:
                self._move(run, e, run in back)
            elif kind == "spent":
                self._spent(run, e, run in back)

    def _move(self, run: RunId, e: dict[str, Any], back: bool) -> None:
        spans, at = self.steps.setdefault(run, []), stamp(e["at"])
        if spans and spans[-1][1] is None:
            spans[-1][1] = at
        step = e["step"] if e["type"] == "step" and e["state"] == "running" else "your-review" if e["type"] == "finished" else ""  # your talk about a draft runs outside any step
        if step:
            spans.append([at, None, step, back])

    def _spent(self, run: RunId, e: dict[str, Any], back: bool) -> None:
        if "models" in e:  # only a one-shot call has it
            self.calls.append((stamp(e["at"]), e["step"], back, run, e.get("model", ""), e["usd"] or 0))
            return
        again = back if e["step"] == "your-review" else e.get("round", 0) > 0
        self.ids |= dict.fromkeys(e.get("ids", ()), (e["step"], again, run))
        if not e.get("check"):
            self.rounds.setdefault((run, e["step"]), []).append((stamp(e["at"]), again if "round" in e or e["step"] == "your-review" else None))

    def of(self, message: str, at: float, folder: str) -> tuple[str, bool, RunId | None]:
        """The group, rework and run of a message."""
        if found := self.ids.get(message):
            return group_of(found[0]), found[1], found[2]
        if folder in self.principal:
            return "principal", False, None
        if not (runs := self.folders.get(folder)):
            return OWN, False, None
        running = [(start, step, back, run) for run in runs for start, end, step, back in self.steps.get(run, []) if start <= at and (end is None or at < end + 1)]  # the log has whole seconds
        if not running:
            return "other", False, next(reversed(runs))
        start, step, back, run = max(running)
        again = next((again for logged, again in self.rounds.get((run, step), []) if logged >= start), None)
        return group_of(step), back if again is None else again, run


def _files(since: float) -> Iterator[tuple[str, Path]]:
    """Each transcript written since then, with its project folder, subagents' included. A folder that can't be read raises, where `glob` would hide it."""
    projects = transcripts.claude_config() / "projects"

    def failed(error: OSError) -> None:
        if not isinstance(error, FileNotFoundError):
            raise error

    for where, folders, names in os.walk(projects, onerror=failed):
        folders.sort()
        for path in sorted(Path(where, name) for name in names if name.endswith(".jsonl")):
            try:
                changed = path.stat().st_mtime
            except FileNotFoundError:  # deleted during the read
                continue
            if changed >= since:
                yield path.relative_to(projects).parts[0], path


def _messages(since: float) -> dict[str, tuple[float, str, str, dict[str, Any]]]:
    """By id, when each message began, its project folder, model and final usage."""
    found: dict[str, tuple[float, str, str, dict[str, Any]]] = {}
    for folder, path in _files(since):
        try:
            for at, message in transcripts.turns(path):
                if "id" not in message or message.get("model") == cost.SYNTHETIC:
                    continue
                first, where, model, usage = found.get(message["id"], (at, folder, "", {}))
                if message.get("usage", {}).get("output_tokens", 0) >= usage.get("output_tokens", 0):
                    model, usage = message.get("model", ""), message.get("usage", {})
                found[message["id"]] = min(at, first), where, model, usage
        except FileNotFoundError:
            continue
    return found


def _totals(ties: Ties, messages: dict[str, tuple[float, str, str, dict[str, Any]]], days: list[int]) -> dict[int, dict[tuple[Any, ...], float]]:
    """The set of each day: its dollars by each mix of `MIX`."""
    totals: dict[int, dict[tuple[Any, ...], float]] = {day: defaultdict(float) for day in days}
    for message, (at, folder, model, usage) in messages.items():
        if (day := int(at // DAY)) in totals:
            group, again, run = ties.of(message, at, folder)
            usd = cost.usd(model, usage)
            totals[day][group, _family(model), again, *_work_item(run)] += cost.dearest(usage) if usd is None else usd
    for at, step, again, run, model, usd in ties.calls:
        if (day := int(at // DAY)) in totals:
            totals[day][group_of(step), _family(model), again, *_work_item(run)] += usd
    return totals


def fill(engine: Engine, asked: bool) -> list[str]:
    """Logs what is missing of each whole day not yet done, oldest first, and gives the days it added to. `asked` is for the command, which goes as far back as the transcripts do."""
    with (engine.store.root / LOCK).open("a") as held:
        try:
            fcntl.flock(held, fcntl.LOCK_EX | (0 if asked else fcntl.LOCK_NB))
        except BlockingIOError:
            return []  # another tick or the command is at it
        now, state, settings = engine.clock(), read_state(engine.store, STATE), claude_settings()
        if not asked and "failed" in state and 0 <= now - state["failed"] < AGAIN:
            return []
        host = host_of(settings.get("env") or {}) or socket.gethostname()
        events = engine.store.history()
        logged = [e for e in events if e["type"] == "spend_day" and e["host"] == host]
        done = set(state.get("done", []))
        whole = max(0, int(-(-(now - settings.get("cleanupPeriodDays", KEPT) * DAY) // DAY)))  # Claude Code has begun to clear any day before this one
        if asked:
            first = whole
        elif done:
            first = _number(max(done)) + 1
        elif logged:  # the state is lost, and the last day logged may be half done
            first = _number(max(e["day"] for e in logged))
        else:
            first = int(now // DAY) - 1
        days = [day for day in range(max(first, whole), int((now - AFTER) // DAY)) if _date(day) not in done]
        if not days:
            return []
        try:
            messages = _messages(days[0] * DAY)
        except OSError as failed:
            engine.store.write(STATE, state | {"failed": now})
            print(f"workshop: {failed}")  # the path goes to the screen alone, as no event may hold one
            raise ToolError(f"A transcript can't be opened ({failed.strerror}), so no day is logged. A tick tries again in an hour.") from None
        if asked:  # a day before the oldest transcript would have its one-shot calls alone
            oldest = min((int(at // DAY) for at, *_ in messages.values()), default=None)
            days = [day for day in days if oldest is not None and day >= oldest]
        totals = _totals(Ties(events, engine.store.root), messages, days)
        have = {(e["day"], *(e[name] for name in MIX)) for e in logged}
        filled = []
        for day, found in totals.items():
            new = {mix: usd for mix, usd in sorted(found.items()) if (_date(day), *mix) not in have}
            for mix, usd in new.items():
                engine.store.note("workshop", "spend", "spend_day", day=_date(day), host=host, **dict(zip(MIX, mix, strict=True)), usd=round(usd, 6))
            done.add(_date(day))
            engine.store.write(STATE, {"done": sorted(done)})
            if new:
                filled.append(_date(day))
        return filled


def tick_last(engine: Engine, cfg: dict[str, Any], root: Path) -> None:
    if not cfg.get("live_check", {}).get("inside"):  # it would log this machine's spend a second time: spend_day.md
        fill(engine, asked=False)


def fill_spend(engine: Engine, cfg: dict[str, Any], argv: list[str], locked: Callable) -> None:
    filled = fill(engine, asked=True)
    print(f"Filled {filled[0]} to {filled[-1]}." if filled else "No past day needed filling.")


COMMANDS = {"fill-spend": Command("fill-spend", 0, fill_spend, does="What it does: It touches no run. It logs what this machine spent on each past day that has no `spend_day` events yet.\nNext: No run moves. Where it stops partway, run it again to carry on.\nUndo: None. Workshop can't take events back out of its log.")}
