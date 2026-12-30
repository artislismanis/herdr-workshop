"""What GitHub said of each PR the tick held, so a tick where nothing changed asks it little: features/merge_by_tick.md, "What a held PR costs"."""

import hashlib
import json
from collections.abc import Callable, Collection
from dataclasses import asdict
from functools import partial
from types import SimpleNamespace
from typing import TYPE_CHECKING, Any, TypeVar

from . import work_item_copy
from .engine_base import TICK_MERGE_READS, STOPS
from .sources import WorkItem
from .store import Run
from .tools import GUESSED

if TYPE_CHECKING:
    from .engine import Engine

T = TypeVar("T")
ONCE = ("open_stack", "closes")
NO_STACK = {"in_stack": False, "open_below": []}
RULES = ("required_checks", "review_asked", "rulesets_ask_review", "strict")
SAVED = (*NO_STACK, *RULES, "pr_state", "checks", "author", "against_base", "behind", "files_between", "tested_base", "merged_as", "runs_on", "commit_sha", "commit_checks", "blockers", "open_threads", "timeline", "head_branch", "key_changes")


class Changed(Exception):
    """The saved answers can't settle this look, so it is made again on fresh ones."""


class Reads:
    """Stands in for `engine.tools` while the tick looks at one PR in no stack. With `saved` it gives the answers of an earlier look, else it keeps the ones it reads."""

    def __init__(self, tools: Any, now: dict[Any, Any], look: dict[str, Any], saved: dict[str, Any] | None = None) -> None:
        self.tools, self.now, self.look, self.saved = tools, now, look, saved
        self.answers: dict[str, Any] = {}
        self.rules: dict[str, Any] = {}
        self.work_item: dict[str, Any] = {}
        self.failed = False

    def __getattr__(self, name: str) -> Any:
        found = getattr(self.tools, name)
        return partial(self._read, name, found) if name in ONCE + SAVED else found

    def once(self, key: tuple[Any, ...], read: Callable[[], Any]) -> Any:
        """A read of this tick, used again only where saved answers are: nothing starts on it."""
        if self.saved is None or key not in self.now:
            self.now[key] = read()
        return self.now[key]

    def _read(self, name: str, call: Callable[..., Any], *args: Any, **how: Any) -> Any:
        if name in ONCE:
            return self.once((name, *args), partial(call, *args, **how))
        key = json.dumps([name, *args])
        try:
            if name in RULES:
                self.rules[args[1]] = _once(self.now, ("rules", args[0].split("/pull/")[0], args[1]), partial(self.tools.branch_rules, *args[:2]))
            if self.saved is None:
                self.answers[key] = call(*args, **how)
                return self.answers[key]
        except STOPS:
            self.failed = True
            raise
        if name in NO_STACK:
            return NO_STACK[name]
        if key not in self.saved["answers"] or name in RULES and self.rules[args[1]] != self.saved["rules"].get(args[1]):
            raise Changed
        return self.saved["answers"][key]

    def whole(self) -> bool:
        """Whether each answer was read in full, and at the commits of the look."""
        pr = self.look["pr"]
        at = {"checks": lambda args, found: found[0] == pr["headRefOid"], "commit_sha": lambda args, found: args[1] != pr["baseRefName"] or found == pr["baseRef"]["target"]["oid"]}
        asked = [(json.loads(key), found) for key, found in self.answers.items()]
        return not (self.failed or GUESSED) and all(at[name](args, found) for (name, *args), found in asked if name in at)


class Unwritten:
    """Stands in for `engine.store` on a look with saved answers. What would change a file there starts the look again."""

    def __init__(self, store: Any) -> None:
        self.store = store

    def __getattr__(self, name: str) -> Any:
        return getattr(self.store, name)

    def write(self, name: str, data: dict[str, Any]) -> None:
        if data != self.store.read(name):
            raise Changed

    def _again(self, *_: Any, **__: Any) -> None:
        raise Changed

    save = event = note = decided = _again


def _once(now: dict[Any, Any], key: tuple[Any, ...], read: Callable[[], Any]) -> Any:
    if key not in now:
        now[key] = read()
    return now[key]


def replaying(tools: Any) -> bool:
    return isinstance(tools, Reads) and tools.saved is not None


def labels(engine: "Engine", name: str, key: str, read: Callable[[], list[str]]) -> list[str]:
    return engine.tools.once(("labels", name, key), read) if isinstance(engine.tools, Reads) else read()


def work_item(tools: Any, read: Callable[[], WorkItem]) -> WorkItem:
    """The saved one stands in only where the look holds its text."""
    if replaying(tools) and tools.saved["work_item"]:
        return WorkItem(**tools.saved["work_item"])
    found = read()
    if isinstance(tools, Reads) and found.url and found.url == (tools.look.get("item") or {}).get("url"):
        tools.work_item = asdict(found)
    return found


def release_steps(engine: "Engine", run: Run, pr: dict[str, Any]) -> list[str]:
    """The release steps of the PR, off the saved work item where that may stand in."""
    source_for = engine.source_for
    kept: Any = SimpleNamespace(get=lambda key: work_item(engine.tools, lambda: source_for(run).get(key)))
    engine.source_for = lambda run: kept
    try:
        return engine._release_steps(run, pr)[0]
    finally:
        engine.source_for = source_for


def rated(engine: "Engine", read: Callable[[], T]) -> T:
    """read(), with the labels it reads kept for the looks of this tick."""
    tools = engine.tools
    engine.tools = Reads(tools, engine.looks, {}, {"answers": {}, "rules": {}, "work_item": {}})
    try:
        return read()
    finally:
        engine.tools = tools


def acting(engine: "Engine") -> None:
    """Called before the tick acts on a PR. No act rests on a saved answer, so a look that uses them starts again on fresh ones."""
    if replaying(engine.tools):
        raise Changed
    if isinstance(engine.tools, Reads):
        engine.tools = engine.tools.tools


def forget(engine: "Engine", urls: Collection[str]) -> None:
    """Drops the saved answers for these PRs, so the next look at each reads all afresh."""
    saved = engine.store.read(TICK_MERGE_READS)
    if saved.keys() & set(urls):
        engine.store.write(TICK_MERGE_READS, {url: entry for url, entry in saved.items() if url not in urls})


def settled(engine: "Engine", run: Run, go: Callable[[], T]) -> T:
    """go(), a look at the PR of the run, on the saved answers where one read of GitHub shows no change since. Any other look reads all afresh and is saved, unless it acts or a read fails."""
    tools, store, url = engine.tools, engine.store, run.pr
    look = _look(engine, run)
    if not look or _once(engine.looks, ("open_stack", url), partial(tools.open_stack, url)):
        return go()
    mark = hashlib.sha256(json.dumps(look, sort_keys=True).encode()).hexdigest()
    saved = engine.store.read(TICK_MERGE_READS).get(url, {})
    if saved.get("look") == mark:
        before = dict(engine.holds), dict(engine.verdicts), dict(engine.next_up)
        engine.tools, engine.store = Reads(tools, engine.looks, look, saved), Unwritten(store)
        try:
            return go()
        except (Changed, LookupError, TypeError, ValueError):  # the last three are a damaged file, and a fault of another kind comes back below
            engine.holds, engine.verdicts, engine.next_up = before
        finally:
            engine.tools, engine.store = tools, store
    GUESSED.clear()
    reads = engine.tools = Reads(tools, engine.looks, look)
    try:
        found = go()
        held = engine.tools is reads
    finally:
        engine.tools = tools
    if held and reads.whole():
        still = {r.pr for r in engine.store.all() if not r.over}
        kept = {pr: entry for pr, entry in engine.store.read(TICK_MERGE_READS).items() if pr in still}
        engine.store.write(TICK_MERGE_READS, kept | {url: {"look": mark, "answers": reads.answers, "rules": reads.rules, "work_item": reads.work_item}})
    return found


def _look(engine: "Engine", run: Run) -> dict[str, Any] | None:
    def read() -> dict[str, Any] | None:
        try:
            item = work_item_copy.loaded(engine.store.files(run))["work_item"]["url"]
        except (OSError, ValueError, LookupError, TypeError):  # no copy, so the source is asked each time
            item = ""
        try:
            return engine.tools.tick_merge_look(run.pr, item)
        except STOPS as failed:
            print(f"land: {run.pr} is read in full, as the short look at it failed: {failed}")
            return None

    return _once(engine.looks, ("look", run.pr), read)
