"""work-item.json: the work item as its run last read it, so a step needn't ask the source. docs/reference/run-files.md says who still reads it live."""

import json
from collections.abc import Callable
from dataclasses import asdict
from pathlib import Path
from typing import Any

from .sources import Source, WorkItem
from .store import Run, Store, write_json

FILE = "work-item.json"  # agents are kept from writing it
Read = tuple[WorkItem, list[tuple[str, str]]]


def loaded(folder: Path) -> Any:
    """What the copy in this run folder holds."""
    return json.loads((folder / FILE).read_text(encoding="utf-8"))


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
        read = live(source(), run.key)
        save(store, run, read)
        return read


def _parsed(found: Any) -> Read:
    if not found["steered"]:  # a copy from before `steers` lacks it
        raise KeyError("steered")
    work_item = WorkItem(**found["work_item"])
    if not all(isinstance(text, str) for text in (work_item.key, work_item.title, work_item.body, work_item.url, work_item.context)):
        raise TypeError("a field of the work item is no text")
    return work_item, [(str(key), str(text)) for key, text in found["decided"]]
