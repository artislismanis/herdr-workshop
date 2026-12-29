"""The load of this machine beside the runs on it, as `machine` events from a tick: machine.md."""

import fcntl
import time
from pathlib import Path
from typing import Any

from .. import cores, suite, system
from ..engine import Engine
from ..events import ID, NAME, NUMBER, Event, Field
from ..launch import running, slots_used
from ..store import read_state
from ..tools import claude_settings
from .otel import host_name

PROC = Path("/proc")
AWAKE = time.monotonic  # stands still while the machine sleeps, as the counters of the system do: machine.md
STATE, LOCK = "machine.json", "machine.lock"  # the state has the last event's time and counters
EVERY = 5 * 60  # seconds from one event to the next, at least
WAITS = {"cpu_wait": "cpu", "memory_wait": "memory", "io_wait": "io"}
EVENTS = {
    "machine": Event(
        "2026-12-29",
        "The load of this machine and the runs on it, logged by a tick at most every five minutes, under `workshop` and `machine`. A share is from 0 to 100.",
        {
            "host": Field("the `host` of your telemetry tags, else the name of the machine", mark=NAME),
            "cores": Field("the number of cores", mark=NUMBER),
            "load": Field("the load average over five minutes", mark=NUMBER),
            "ram": Field("the share of memory in use", mark=NUMBER),
            "swap": Field("the share of swap in use, 0 where there is no swap", mark=NUMBER),
            "runs": Field("the live runs, which are those that count towards `max_active`", mark=NUMBER),
            "steps": Field("a list of the step each live run is in. A run file that can't be read has none", mark=ID),
            "agents": Field("the Claude sessions open on this machine", mark=NUMBER),
        },
        {
            "cpu": Field("the share of processor time in use, on average since the last event", mark=NUMBER),
            "cpu_wait": Field("the share of time since the last event in which some task waited for a processor", mark=NUMBER),
            "memory_wait": Field("the same for memory", mark=NUMBER),
            "io_wait": Field("the same for the disk", mark=NUMBER),
            "seconds": Field("the seconds since the last event, sleep included", mark=NUMBER),
            "tests_running": Field("the test runs of `workshop suite` that have cores", mark=NUMBER),
            "tests_waiting": Field("the test runs of `workshop suite` that wait for cores or for their turn", mark=NUMBER),
        },
    )
}


def _number(found: Any) -> bool:
    return type(found) in (int, float) and abs(found) < 1e18  # false for NaN too


def _counters() -> dict[str, Any]:
    """The running totals of the system, which the next event takes its averages from."""
    try:
        boot = (PROC / "sys" / "kernel" / "random" / "boot_id").read_text(encoding="utf-8").strip()
    except FileNotFoundError:
        boot = ""
    idle, total, _ = system.cpu_ticks(PROC)
    waited = {name: found for name, resource in WAITS.items() if (found := system.waited_total(resource, PROC)) is not None}
    return {"boot": boot, "idle": idle, "total": total, "mono": AWAKE(), **waited}


def _since(before: dict[str, Any], now: dict[str, Any]) -> dict[str, Any]:
    """Each figure that needs the last event's counters. None where those are damaged or from before a restart."""
    if not (all(_number(before.get(name)) for name in ("at", "mono", "idle", "total")) and before.get("boot") == now["boot"] and now["total"] > before["total"] and now["mono"] > before["mono"]):
        return {}
    busy = now["total"] - before["total"]
    found = {"cpu": system.percent(busy - (now["idle"] - before["idle"]), busy)}
    for name in WAITS:
        if name in now and _number(before.get(name)) and now[name] >= before[name]:
            found[name] = system.percent((now[name] - before[name]) / 1_000_000, now["mono"] - before["mono"])
    found = {name: round(share, 1) for name, share in found.items()}
    if now["at"] > before["at"]:  # not where the clock moved back
        found["seconds"] = round(now["at"] - before["at"])
    return found


def _figures(engine: Engine) -> dict[str, Any]:
    """What stands now, with no earlier reading needed."""
    memory = system.meminfo(PROC)
    total, swap = memory["MemTotal"], memory["SwapTotal"]
    found = {
        "host": host_name(claude_settings().get("env") or {}),
        "cores": system.cpu_ticks(PROC)[2],
        "load": system.load_5m(PROC),
        "ram": round(system.percent(total - memory["MemAvailable"], total), 1),
        "swap": round(system.percent(swap - memory["SwapFree"], swap), 1) if swap else 0.0,
        "runs": slots_used(engine),
        "steps": sorted(run.current["id"] for run in running(engine) if run.current),
        "agents": system.agents_open(PROC),
    }
    if tests := cores.look(suite.line_root() / cores.POOL):
        found |= {"tests_running": tests[0], "tests_waiting": tests[1]}
    return found


def log(engine: Engine) -> None:
    """One event where the last is five minutes old or the clock has moved back past it."""
    if not (PROC / "stat").exists():  # no Linux, so nothing to read
        return
    with (engine.store.root / LOCK).open("a") as held:
        try:
            fcntl.flock(held, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return  # another tick is at it
        before, now = read_state(engine.store, STATE), engine.clock()
        if _number(before.get("at")) and 0 <= now - before["at"] < EVERY:
            return
        counters = {"at": now, **_counters()}
        figures = _figures(engine) | _since(before, counters)
        engine.store.write(STATE, counters)  # first, so a kill here loses an event and never adds one
        engine.store.note("workshop", "machine", "machine", **figures)


def consult(engine: Engine, cfg: dict[str, Any]) -> None:
    """Runs before the tick takes the lock, so a tick that never gets it logs too: machine.md."""
    if not cfg.get("live_check", {}).get("inside"):  # it would log this machine a second time
        log(engine)
