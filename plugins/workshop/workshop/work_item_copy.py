"""work-item.json: the work item as its run last read it, so a step needn't ask the source. docs/reference/run-files.md says who still reads it live."""

import json
from collections.abc import Callable
from dataclasses import asdict
from pathlib import Path
from typing import Any

from .engine_base import Stop
from .sources import Source, WorkItem
from .store import Run, Store, utc, write_json

FILE = "work-item.json"  # agents are kept from writing it
Read = tuple[WorkItem, list[tuple[str, str]]]


class NeedsYes(Stop, ValueError):
    """The work item waits for a yes to a later edit. It is one of `STOPS` too, so whatever catches a failed read catches this."""


def loaded(folder: Path) -> Any:
    """What the copy in this run folder holds."""
    return json.loads((folder / FILE).read_text(encoding="utf-8"))


def over_cap(store: Store, repo: str, key: str) -> str:
    """When the work item was last started with --over-cap, which was a yes to it as it stood, or nothing."""
    return max((e["at"] for e in store.history() if e["type"] == "claimed" and e.get("override") and (e["repo"], e["key"]) == (repo, key)), default="")


def covered(store: Store, run: Run, source: Source) -> Source:
    """The source of a run that reads its work item again. It stops where someone who doesn't steer edited the work item since the run began, with no new yes: docs/reference/safety.md."""
    if not (run.on_a_pr or run.preparing or run.sweeping or run.independent):  # those start with no yes to their text
        source.yes, source.since = over_cap(store, run.repo, run.key), utc(run.begun)  # type: ignore[attr-defined]
        if reason := source.guard(run.key, run.below) if run.below else source.guard(run.key):  # type: ignore[call-arg]  # as in `Engine.start`
            raise NeedsYes(f"{run.key}: {reason}", "rule", word="work-item-changed")
    return source


def live(source: Source, key: str) -> Read:
    """The work item from its source, and what the work items before it agreed."""
    return source.get(key), source.upstream(key) if hasattr(source.__class__, "upstream") else []  # type: ignore[attr-defined]  # only work item sources have it


def save(store: Store, run: Run, read: Read) -> None:
    write_json(store.files(run) / FILE, {"work_item": asdict(read[0]), "decided": read[1], "steered": True})


def kept(store: Store, run: Run, source: Callable[[], Source]) -> Read:
    """The copy. With none, a damaged one or one that may hold comments from people who don't steer, the source is asked and its answer saved."""
    try:
        return _parsed(loaded(store.files(run)))
    except (OSError, ValueError, KeyError, TypeError):
        read = live(covered(store, run, source()), run.key)
        save(store, run, read)
        return read


def _parsed(found: Any) -> Read:
    if not found["steered"]:  # a copy from before `steers` lacks it
        raise KeyError("steered")
    work_item = WorkItem(**found["work_item"])
    if not all(isinstance(text, str) for text in (work_item.key, work_item.title, work_item.body, work_item.url, work_item.context)):
        raise TypeError("a field of the work item is no text")
    return work_item, [(str(key), str(text)) for key, text in found["decided"]]
