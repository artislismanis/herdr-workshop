"""Starts a waiting merge of the tick once its last check has passed, with no wait for the next pass: land_soon.md."""

from collections.abc import Callable
from functools import partial
from typing import Any

from .. import basewatch, schedule
from ..engine import STOPS, Engine
from ..engine_base import BASES, CI_SETTLE, MERGING, ci_state
from ..finishing import on_its_own
from ..launch import STARTED, acts_of, code_commit, config, repo_of
from ..merging import finish_saved, landing_on, sole
from ..tick import log_change
from ..tools import owner_repo
from . import Command
from .land import NEXT
from .land import tick_ended as pick_next

USAGE = "land-soon"
EVERY = 20  # seconds between two looks at the waiting merges
ONLY = "land-soon.lock"  # held for as long as the one process runs


def waiting(engine: Engine) -> dict[str, dict[str, Any]]:
    """The merges the tick saved, and each PR it has first in line. Your own go keeps its own wait."""
    return engine.store.read(NEXT) | {url: entry for url, entry in engine.store.read(MERGING).items() if entry.get("tick")}


def passed(engine: Engine, cfg: dict[str, Any], url: str, entry: dict[str, Any]) -> tuple[Any, ...] | None:
    """What the checks of a waiting merge read, where each has passed, on the PR and on its base. None until then."""
    stack = entry.get("stack", {})
    if engine.clock() - entry["since"] < CI_SETTLE or entry.get("fixing") and not entry["fixed"]:
        return None
    found = []
    for layer in stack or [url]:
        head, checks = engine.tools.checks(layer)
        if head == entry["from"] and not (stack or entry.get("ready") or entry.get("level")):
            return None  # GitHub hasn't made the update yet
        if ci_state(checks) != "passed":
            return None
        found.append((head, checks))
    usual = cfg["repos"][repo_of(cfg, url)[0]].get("base", "main")
    base, slug = basewatch.base_of(engine, url, entry["branch"], usual), owner_repo(url)
    tip = engine.tools.commit_checks(slug, engine.tools.commit_sha(slug, base))
    return (found, tip) if ci_state(tip) == "passed" else None


def due(engine: Engine, cfg: dict[str, Any]) -> dict[str, tuple[Any, ...]]:
    """Each waiting merge whose checks have passed, with what they read, less those acted on as they read now. Looks at most every EVERY seconds."""
    if not (entries := waiting(engine)) or engine.clock() - engine.soon.get("at", float("-inf")) < EVERY or engine.github_meter().held():
        return {}
    engine.soon["at"] = engine.clock()
    engine.tools.cool()
    found = {}
    for url, entry in entries.items():
        why = ""
        try:
            if (read := passed(engine, cfg, url, entry)) and engine.soon.get(url) != read:
                found[url] = read
        except STOPS as failed:  # the next look asks again
            why = f"looking at the waiting merge of {url}: {failed}"
        log_change(engine, f"land_soon {url}", why, "workshop", "land_soon")
    return found


def act(engine: Engine, cfg: dict[str, Any], ready: dict[str, tuple[Any, ...]], merged: bool = False) -> None:
    """One turn at the lock. Where a merge went in or a wait ended, the next PR in line is picked at once."""
    before, first = set(waiting(engine)), ready.keys() & engine.store.read(NEXT).keys()
    for url, read in ready.items():
        if finish_saved(engine, cfg, url):
            engine.soon[url] = read
    if (merged or first or set(waiting(engine)) != before) and not pick_next(engine, cfg):
        for url in ready:
            engine.soon.pop(url, None)  # the process that was busy may not have seen it, so look again


def between_runs(engine: Engine, cfg: dict[str, Any]) -> None:
    """A tick holds the lock for long, so it starts a waiting merge itself between two runs."""
    if landing_on(cfg) and (ready := due(engine, cfg)):
        kept = dict(engine.holds), dict(engine.verdicts), dict(engine.next_up)  # the tick writes its own at its end
        act(engine, cfg, ready)
        engine.holds, engine.verdicts, engine.next_up = kept


def merged_since(engine: Engine, at: float) -> bool:
    """Whether workshop has merged a PR since then."""
    return any(merge["at"] > at for merge in engine.store.read(BASES).values())


def start(engine: Engine) -> None:
    try:
        on_its_own("land-soon")
    except OSError as failed:
        engine.store.note("workshop", "land_soon", "check_failed", reason=f"starting the look at waiting merges, which the next tick makes instead: {failed}")


def after_merge(engine: Engine, cfg: dict[str, Any]) -> None:
    """For a merge made by a command, so the next PR in line needn't wait for the tick."""
    if landing_on(cfg) and merged_since(engine, engine.clock() - EVERY):
        start(engine)


def tick_ended(engine: Engine, cfg: dict[str, Any]) -> None:
    if landing_on(cfg) and waiting(engine):
        start(engine)


def land_soon(engine: Engine, cfg: dict[str, Any], argv: list[str], locked: Callable) -> None:
    engine.person = False  # it starts only what the tick saved, whoever runs this
    with sole(engine, ONLY) as mine:
        if not mine:
            return
        since = engine.clock() - EVERY
        while code_commit() == STARTED:
            cfg = config()  # afresh, as `[lead] act` can change while this waits
            engine.acts = acts_of(cfg)
            if not landing_on(cfg) or schedule.show() == "off":
                return
            merged = merged_since(engine, since)
            if not (merged or waiting(engine)):
                return
            if (ready := due(engine, cfg)) or merged:
                since = engine.clock()
                engine.holds, engine.verdicts = {}, {}
                locked(partial(act, engine, cfg, ready, merged))
            engine.wait(EVERY)
    start(engine)  # the code changed, and only a process on the new code gets the lock


COMMANDS = {"land-soon": Command(USAGE, 0, land_soon)}
