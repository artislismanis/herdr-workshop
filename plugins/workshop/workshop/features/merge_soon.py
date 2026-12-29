"""Picks a PR as its run ends, and starts a waiting merge of the tick once its last check has passed: merge_soon.md."""

from collections.abc import Callable, Collection
from functools import partial
from statistics import median
from tomllib import TOMLDecodeError
from typing import Any

from .. import basewatch, features, merge_reads, proven, schedule
from ..engine import STOPS, Engine
from ..engine_base import BASES, CI_SETTLE, TICK_MERGE_HELD, MERGING, VERDICTS, ci_state
from ..finishing import on_its_own
from ..launch import MOVED, STARTED, acts_of, bad_config, code_commit, config, repo_of
from ..merging import TICK_MERGE_LOCK, delivered, delivers, finish_saved, tick_merge_on, settle_sent, sole
from ..shell import ToolError
from ..store import Run, read_state, stamp
from ..tick import hooked, log_change
from ..tools import BASE_RED, owner_repo
from ..without_me import allowed
from . import Command, merge_clash, merge_together
from .merge_by_tick import LOOK, NEXT
from .merge_by_tick import tick_ended as pick_next

USAGE = "merge-soon"
EVERY = 20  # seconds between two looks at the waiting merges
ONLY = "land-soon.lock"  # held for as long as the one process runs
ENDS = ("finished", "restack_ended")  # the events a delivery run ends with


def waiting(engine: Engine) -> dict[str, dict[str, Any]]:
    """The merges the tick saved, each PR it has first in line and each trial. Your own go keeps its own wait."""
    return engine.store.read(NEXT) | {url: entry for url, entry in engine.store.read(MERGING).items() if entry.get("tick")} | merge_together.watched(engine.store)


def asked(engine: Engine) -> bool:
    """Whether a run has ended green since the last pick. Not while the hourly limit of GitHub holds, as the next tick picks then."""
    return bool(read_state(engine.store, LOOK)) and not engine.github_meter().held()


def short(engine: Engine, url: str) -> bool:
    """Whether the last turn found the tip of the base neither passed nor proven."""
    return any(engine.tip_was.get(layer) == "" for layer in engine.store.read(MERGING).get(url, {}).get("stack") or [url])


def passed(engine: Engine, cfg: dict[str, Any], url: str, entry: dict[str, Any]) -> tuple[Any, ...] | None:
    """What the checks of a waiting merge read, where each has passed on the PR, and on its base or that is proven. None until then.

    It ends in proven.PROVEN where the proof stands in for the checks on the base.
    """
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
    sha = engine.tools.commit_sha(slug, base)
    tip = engine.tools.commit_checks(slug, sha)
    read = found, sha, tip
    if ci_state(tip) == "passed" and not (engine.soon.get(url) == read and short(engine, url)):
        return read
    differing = engine.soon.setdefault("differing", set())  # commits that no later read can prove
    if sha in differing or any(c["state"] in BASE_RED for c in tip):
        return None
    if (said := proven.of_tip(engine.tools, slug, base, sha)) != proven.PROVEN:
        differing.update([sha] if said == proven.DIFFERS else [])
        return None
    return *read, said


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
            read = merge_together.news(engine, url, entry) if "since" not in entry else passed(engine, cfg, url, entry)
            if read and engine.soon.get(url) != read:
                found[url] = read
        except STOPS as failed:  # the next look asks again
            why = f"looking at the waiting merge of {url}: {failed}"
        log_change(engine, f"merge_soon {url}", why, "workshop", "merge_soon")
    return found


def try_pairs(engine: Engine, cfg: dict[str, Any]) -> None:
    """The trial merges, which come before a merge and can take minutes."""
    if tried := hooked(engine, "merge_clash", "consult", partial(merge_clash.consult, engine, cfg, age=0)):
        hooked(engine, "merge_clash", "settle", partial(merge_clash.settle, engine, tried))


def act(engine: Engine, cfg: dict[str, Any], ready: dict[str, tuple[Any, ...]], merged: bool = False) -> None:
    """One turn at the lock. Where a run ended green, a merge went in or a wait ended, the next PR in line is picked at once."""
    if engine.store.across_held():
        return
    merged = merged or asked(engine)
    before, first = set(waiting(engine)), ready.keys() & (engine.store.read(NEXT).keys() | merge_together.watched(engine.store).keys())
    engine.unanswered.clear()
    engine.tip_was.clear()
    settle_sent(engine, cfg)  # first, as a merge that went in unread is no base for the next one yet
    for url, read in ready.items():
        if finish_saved(engine, cfg, url):
            engine.soon[url] = read
    keep_reasons(engine, ready.keys())
    proved = {url for url, read in ready.items() if read[-1] == proven.PROVEN}
    merge_reads.forget(engine, proved)  # a tick can have saved that the tip was not proven: merge_soon.md, "The look"
    busy = (merged or first or set(waiting(engine)) != before) and not pick_next(engine, cfg)
    for url in ready if busy else ready.keys() & engine.unanswered | {url for url in proved if short(engine, url)}:
        engine.soon.pop(url, None)  # the process that was busy, or the failed read, may not have seen it, so look again


def keep_reasons(engine: Engine, looked_at: Collection[str]) -> None:
    """Carries over why each other saved merge waits, as the pick writes the reasons afresh and only a tick looks at all of them."""
    held, judged = engine.store.read(TICK_MERGE_HELD), engine.store.read(VERDICTS).get("prs", {})
    for url, entry in engine.store.read(MERGING).items():
        for layer in entry.get("stack", [url]) if url not in looked_at else []:
            if layer in held:
                engine.holds.setdefault(layer, held[layer])
            if layer in judged:
                engine.verdicts.setdefault(layer, judged[layer])


def between_runs(engine: Engine, cfg: dict[str, Any]) -> None:
    """A tick holds the lock for long, so it picks the PR of a run that ended and starts a waiting merge itself between two runs."""
    if not tick_merge_on(cfg) or engine.store.across_held():
        return
    with sole(engine, TICK_MERGE_LOCK) as free:  # let go before the pick, which else finds it taken: merge_soon.md, "As a run ends"
        pass
    if not free:  # before due() and asked(), as both can call GitHub
        return
    ready, request = due(engine, cfg), read_state(engine.store, LOOK)
    tried, at = engine.soon.get("tried", (None, 0))
    if ready or (request != tried or engine.clock() - at >= EVERY) and asked(engine):
        engine.soon["tried"] = request, engine.clock()
        kept = dict(engine.holds), dict(engine.verdicts), dict(engine.next_up)  # the tick writes its own at its end
        try_pairs(engine, cfg)
        act(engine, cfg, ready)
        engine.holds, engine.verdicts, engine.next_up = kept


def merged_since(engine: Engine, at: float) -> bool:
    """Whether workshop has merged a PR since then."""
    return any(merge["at"] > at for merge in engine.store.read(BASES).values())


def start(engine: Engine) -> None:
    try:
        on_its_own("merge-soon")
    except OSError as failed:
        engine.store.note("workshop", "merge_soon", "check_failed", reason=f"starting the look at waiting merges, which the next tick makes instead: {failed}")


def green_pr(engine: Engine, run: Run) -> str:
    """The delivered PR whose merge can have waited for the end of this run alone, or a blank."""
    if run.independent:
        good = [e["verdict"] for e in engine.store.events(run) if e["type"] == "second_ai_verdict"][-1:] == ["PASS"]
    else:
        good = run.fixing or delivers(run)
    runs = engine.store.all() if good else []
    url = run.pr or next((r.pr for r in runs if run.check_of and (r.repo, r.key) == (run.repo, run.check_of)), "")  # a second check has no PR of its own
    delivery = delivered(runs, run.repo, url) if url else None
    return url if delivery and not delivery.merged_by else ""


def run_ended(engine: Engine, run: Run) -> None:
    """Called once the end of a run is saved. The saved request says only that a pick is due, never that a PR can merge."""
    try:
        cfg = config()
    except FileNotFoundError:  # no config lets the tick merge nothing
        return
    if tick_merge_on(cfg) and run.repo in cfg.get("repos", {}) and allowed(cfg, run.repo, "merge") and (url := green_pr(engine, run)):
        engine.store.write(LOOK, {"pr": url, "at": engine.clock()})
        start(engine)


def after_merge(engine: Engine, cfg: dict[str, Any]) -> None:
    """For a merge made by a command, so the next PR in line needn't wait for the tick."""
    if tick_merge_on(cfg) and merged_since(engine, engine.clock() - EVERY):
        start(engine)


def tick_ended(engine: Engine, cfg: dict[str, Any]) -> None:
    if tick_merge_on(cfg) and waiting(engine):
        start(engine)


def allowed_now(engine: Engine) -> dict[str, Any] | None:
    """The config as it is now, or None where the tick is to merge nothing. One that other commands refuse merges nothing either."""
    try:
        cfg = config()
        bad = bad_config(cfg) or features.bad_settings(cfg)
    except (ToolError, TOMLDecodeError) as broken:
        bad = str(broken)
    if bad:
        engine.store.note("workshop", "merge_soon", "check_failed", reason=f"no merge starts between ticks until the config is mended: {bad}")
        return None
    engine.acts = acts_of(cfg)
    return cfg if tick_merge_on(cfg) and schedule.show() != "off" and not engine.store.across_held() else None


def turn(engine: Engine, ready: dict[str, tuple[Any, ...]], merged: bool) -> None:
    """act() on the config as it is right before it, as the wait for the lock and the trial merges can both be long."""
    if not (ready or merged or asked(engine)):
        return  # a tick made the pick during the wait for the lock
    if cfg := allowed_now(engine):
        try_pairs(engine, cfg)
        if cfg := allowed_now(engine):
            act(engine, cfg, ready, merged)


def merge_soon(engine: Engine, cfg: dict[str, Any], argv: list[str], locked: Callable) -> None:
    engine.person = False  # it starts only what the tick saved, whoever runs this
    with sole(engine, ONLY) as mine:
        if not mine:
            return
        since = engine.clock() - EVERY
        while code_commit() == STARTED:
            if not (cfg := allowed_now(engine)):
                return
            merged = merged_since(engine, since)
            if not (merged or waiting(engine) or asked(engine)):
                break
            if (ready := due(engine, cfg)) or merged or asked(engine):
                since = engine.clock()
                engine.holds, engine.verdicts = {}, {}
                try:
                    locked(partial(turn, engine, ready, merged))
                except ToolError as failed:
                    if str(failed) != MOVED:
                        raise
                    break  # an install went in during the wait for the lock
            engine.wait(EVERY)
    if code_commit() != STARTED or asked(engine):  # new code, or a run that ended as this process did, whose own start found the lock taken
        start(engine)


def run_end_to_merge(events: list[dict[str, Any]]) -> list[float]:
    """The seconds from the last end of a delivery run to each merge of its PR by the tick."""
    ended: dict[tuple[str, str, str], float] = {}
    found = []
    for e in [e for e in events if e["type"] in (*ENDS, "merged_by_tick") and e.get("pr")]:
        at = (e["repo"], e["key"], e["pr"])
        if e["type"] in ENDS:
            ended[at] = stamp(e["at"])
        elif at in ended:
            found.append(stamp(e["at"]) - ended[at])
    return [took for took in found if took >= 0]  # below zero, the clock moved back


def stats_figures(events: list[dict[str, Any]]) -> dict[str, Any]:
    took = run_end_to_merge(events)
    return {"run_end_to_merge": {"median_minutes": round(median(took) / 60, 1), "slowest_minutes": round(max(took) / 60, 1), "merges": len(took)} if took else None}


def stats_lines(events: list[dict[str, Any]]) -> list[str]:
    from ..stats import _long  # stats.py loads the feature files

    took = run_end_to_merge(events)
    return [f"End of a run to its merge by the tick: median {_long(median(took))}, slowest {_long(max(took))} ({len(took)} merges)"] if took else []


DOES = "What it does: Merges the PRs the tick has in line, once their checks pass. Workshop starts it by itself. It merges only what the settings of the repo allow. On the way it can mark a draft ready, push an update from the base or start a fix of a conflict. A merge that fails can put its PR back to draft.\nNext: The run of a merged PR goes on to its checks after the merge, or ends.\nUndo: A merge can't be undone, only reverted in a new PR."
COMMANDS = {name: Command(name, 0, merge_soon, does=DOES) for name in (USAGE, "land-soon")}  # `land-soon` is the old name: merge_soon.md
